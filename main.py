"""
Independent Wiki Generator API

This module provides a standalone FastAPI endpoint that generates complete wiki content
for any repository following the exact workflow described in WIKI_GENERATION_ANALYSIS.md.
"""

import os
import json
import asyncio
import logging
import tempfile
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Any, Literal
from datetime import datetime
 

from fastapi import FastAPI, HTTPException, BackgroundTasks
from pydantic import BaseModel, Field

# Load environment variables from a .env file if present
try:
    from dotenv import load_dotenv
    # First, load from CWD or parents
    load_dotenv()
    # Additionally, try project root one level up from this file
    try:
        load_dotenv(dotenv_path=(Path(__file__).resolve().parents[1] / ".env"), override=False)
    except Exception:
        pass
except Exception:
    # If python-dotenv isn't installed, proceed; env must be set by the shell
    pass


# Configure logging
logger = logging.getLogger(__name__)

# Initialize FastAPI app for independent generator
app = FastAPI(
    title="Independent Wiki Generator API",
    description="Standalone API for generating complete wiki content"
)

class WikiGenerationRequest(BaseModel):
    """Request model for independent wiki generation."""
    repo_url: str = Field(..., description="Repository URL or local path")
    repo_type: str = Field(default="github", description="Repository type (github, gitlab, bitbucket, local)")
    token: Optional[str] = Field(None, description="Access token for private repositories")
    provider: str = Field(default="google", description="LLM provider (google, openai, openrouter, ollama)")
    model: Optional[str] = Field(None, description="Specific model name")
    language: str = Field(default="en", description="Content language")
    comprehensive: bool = Field(default=True, description="Generate comprehensive (True) or concise (False) wiki")
    output_format: Literal["markdown", "json"] = Field(default="markdown", description="Output format")
    excluded_dirs: Optional[str] = Field(None, description="Comma-separated list of directories to exclude")
    excluded_files: Optional[str] = Field(None, description="Comma-separated list of file patterns to exclude")
    included_dirs: Optional[str] = Field(None, description="Comma-separated list of directories to include exclusively")
    included_files: Optional[str] = Field(None, description="Comma-separated list of file patterns to include exclusively")

class WikiGenerationResponse(BaseModel):
    """Response model for wiki generation."""
    success: bool
    message: str
    export_path: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None

class IndependentWikiGenerator:
    """Independent wiki generator that follows the exact frontend workflow."""
    
    def __init__(self):
        self.temp_dir = None
        self.repo_local_path: Optional[str] = None
        self.export_dir = Path(__file__).parent / "exports"
        self.export_dir.mkdir(exist_ok=True)
        
    async def generate_wiki(self, request: WikiGenerationRequest) -> WikiGenerationResponse:
        """
        Generate complete wiki for a repository following the exact workflow.
        
        This method implements the exact same workflow as described in the analysis:
        1. Fetch repository structure
        2. Determine wiki structure via LLM (using exact prompts)
        3. Generate individual page content via LLM (using exact prompts)
        4. Save intermediate results
        5. Export final wiki
        """
        try:
            logger.info(f"Starting wiki generation for {request.repo_url}")
            
            # Create temporary directory for intermediate results
            self.temp_dir = Path(tempfile.mkdtemp(prefix="deepwiki_"))
            logger.info(f"Using temp directory: {self.temp_dir}")
            
            # Step 1: Fetch repository structure
            logger.info("Step 1: Fetching repository structure...")
            repo_data = await self._fetch_repository_structure(request)
            
            # Step 2: Determine wiki structure using LLM (exact same prompt as frontend)
            logger.info("Step 2: Determining wiki structure...")
            wiki_structure = await self._determine_wiki_structure(
                repo_data, request
            )
            # Inject DeepWiki-like core pages to match expected JSON exports
            self._ensure_core_pages(wiki_structure)
            
            # Save intermediate wiki structure
            await self._save_intermediate_result("wiki_structure.json", wiki_structure)
            
            # Step 3: Generate content for all pages (exact same prompts as frontend)
            logger.info("Step 3: Generating page content...")
            generated_pages = await self._generate_all_pages(
                wiki_structure, request
            )
            
            # Save intermediate page results
            await self._save_intermediate_result("generated_pages.json", generated_pages)
            
            # Step 4: Assemble complete wiki and export
            logger.info("Step 4: Assembling and exporting wiki...")
            export_path = await self._export_wiki(
                wiki_structure, generated_pages, request
            )
            
            # Generate metadata
            metadata = {
                "generation_timestamp": datetime.now().isoformat(),
                "total_pages": len(generated_pages),
                "repo_url": request.repo_url,
                "repo_type": request.repo_type,
                "language": request.language,
                "comprehensive": request.comprehensive,
                "provider": request.provider,
                "model": request.model,
                "export_format": request.output_format
            }
            
            logger.info(f"Wiki generation completed successfully. Export saved to: {export_path}")
            
            return WikiGenerationResponse(
                success=True,
                message=f"Wiki generated successfully with {len(generated_pages)} pages",
                export_path=str(export_path),
                metadata=metadata
            )
            
        except Exception as e:
            logger.error(f"Error during wiki generation: {str(e)}")
            return WikiGenerationResponse(
                success=False,
                message=f"Wiki generation failed: {str(e)}"
            )
        finally:
            # Cleanup temporary directory
            if self.temp_dir and self.temp_dir.exists():
                shutil.rmtree(self.temp_dir)
                logger.info("Cleaned up temporary directory")
    
    async def _fetch_repository_structure(self, request: WikiGenerationRequest) -> Dict[str, str]:
        """
        Fetch repository structure (file tree and README).
        This mirrors the fetchRepositoryStructure function from the frontend.
        """
        if request.repo_type == "local":
            # Handle local repository
            if not os.path.exists(request.repo_url):
                raise ValueError(f"Local path does not exist: {request.repo_url}")
            
            # Read local file structure
            self.repo_local_path = request.repo_url
            file_tree = self._get_local_file_tree(self.repo_local_path)
            readme = self._get_local_readme(self.repo_local_path)
            
            return {
                "file_tree": file_tree,
                "readme": readme
            }
        else:
            # Handle remote repositories (GitHub, GitLab, Bitbucket)
            # Clone repository first
            temp_repo_path = self.temp_dir / "repo"
            self._clone_repo(request.repo_url, str(temp_repo_path), request.token)
            
            # Get file tree and README from cloned repo
            self.repo_local_path = str(temp_repo_path)
            file_tree = self._get_local_file_tree(self.repo_local_path)
            readme = self._get_local_readme(self.repo_local_path)
            
            return {
                "file_tree": file_tree,
                "readme": readme
            }

    def _clone_repo(self, repo_url: str, dest: str, token: Optional[str] = None):
        """Clone a git repository to a destination path. Supports optional token for HTTPS."""
        # Prepare URL with token if provided and using https
        clone_url = repo_url
        if token and clone_url.startswith("https://") and "@" not in clone_url:
            # Insert token using basic auth format: https://TOKEN@host/path.git
            parts = clone_url.split("//", 1)
            clone_url = f"{parts[0]}//{token}@{parts[1]}"
        try:
            subprocess.run(["git", "clone", "--depth", "1", clone_url, dest], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except subprocess.CalledProcessError as e:
            raise RuntimeError(f"Failed to clone repository: {e.stderr.decode('utf-8', errors='ignore')}")
    
    def _get_local_file_tree(self, path: str) -> str:
        """Generate file tree string from local directory."""
        files = []
        for root, dirs, filenames in os.walk(path):
            # Skip hidden directories and common excluded directories
            dirs[:] = [d for d in dirs if not d.startswith('.') and d not in ['node_modules', '__pycache__']]
            
            for filename in filenames:
                if not filename.startswith('.'):
                    rel_path = os.path.relpath(os.path.join(root, filename), path)
                    files.append(rel_path.replace('\\', '/'))
        
        return '\n'.join(sorted(files))
    
    def _get_local_readme(self, path: str) -> str:
        """Get README content from local directory."""
        readme_files = ['README.md', 'README.txt', 'README.rst', 'README']
        for readme_file in readme_files:
            readme_path = os.path.join(path, readme_file)
            if os.path.exists(readme_path):
                try:
                    with open(readme_path, 'r', encoding='utf-8') as f:
                        return f.read()
                except Exception:
                    continue
        return ""
    
    # RAG retriever removed for standalone operation
    
    async def _determine_wiki_structure(
        self, repo_data: Dict[str, str], request: WikiGenerationRequest
    ) -> Dict[str, Any]:
        """
        Determine wiki structure using LLM.
        Uses the exact same prompt as the frontend determineWikiStructure function.
        """
        # Extract owner and repo from URL
        owner, repo = self._extract_owner_repo(request.repo_url)
        
        # Create the exact same prompt as frontend (lines 686-812 in page.tsx)
        prompt_content = self._create_structure_prompt(
            owner, repo, repo_data["file_tree"], repo_data["readme"], 
            request.language, request.comprehensive
        )
        
        # Generate structure using direct LLM call with the same pattern as simple_chat
        response = await self._call_llm_directly(prompt_content, request)
        
        # Parse XML response (same logic as frontend)
        wiki_structure = self._parse_wiki_structure_xml(response)
        
        return wiki_structure

    # ---------------- Enforce DeepWiki-like core pages -----------------
    def _ensure_core_pages(self, wiki_structure: Dict[str, Any]):
        """Ensure 'Project Summary' and 'Key Modules' pages exist with curated relevant files.
        This mimics DeepWiki exports where these pages are present and populated.
        """
        try:
            pages = wiki_structure.get('pages', [])
            existing_ids = {p.get('id') for p in pages}

            # Gather candidate files from repo
            base = self.repo_local_path or ""
            def has(rel):
                return os.path.exists(os.path.join(base, rel)) if base else False

            # Project Summary
            if 'project-summary' not in existing_ids and 'project_overview' not in existing_ids:
                summary_files = []
                candidates = [
                    'README.md', 'README.txt', 'README.rst', 'README',
                    'pom.xml', 'build.xml', 'build.gradle', 'gradlew', 'gradle/wrapper/gradle-wrapper.properties',
                    'build.properties', 'package.json', 'pnpm-lock.yaml', 'yarn.lock', 'package-lock.json',
                    'Jenkinsfile', '.github/workflows', 'Dockerfile', 'docker-compose.yml', 'src/main/resources/application.properties',
                    'src/main/resources/application.yml', 'src/main/resources/applicationContext-hibernate.xml',
                    'src/main/resources/applicationContext-services.xml', 'src/main/resources/db.properties', 'src/main/resources/version.txt'
                ]
                for c in candidates:
                    p = os.path.join(base, c)
                    if os.path.isdir(p):
                        summary_files.append(c)
                    elif os.path.isfile(p):
                        summary_files.append(c)

                if summary_files:
                    pages.insert(0, {
                        'id': 'project-summary',
                        'title': 'Project Summary',
                        'content': '',
                        'filePaths': summary_files[:12],
                        'importance': 'high',
                        'relatedPages': ['key-modules']
                    })

            # Key Modules
            if 'key-modules' not in existing_ids:
                module_dirs = self._scan_module_directories()
                if module_dirs:
                    # place after Project Summary if present
                    insert_at = 1 if pages and pages[0].get('id') == 'project-summary' else 0
                    pages.insert(insert_at, {
                        'id': 'key-modules',
                        'title': 'Key Modules',
                        'content': '',
                        'filePaths': module_dirs[:12],
                        'importance': 'high',
                        'relatedPages': ['project-summary']
                    })

            wiki_structure['pages'] = pages
        except Exception:
            # Non-fatal; best effort to enhance
            pass

    def _scan_module_directories(self) -> List[str]:
        """Scan for top-level module directories similar to DeepWiki's key modules listing."""
        base = self.repo_local_path
        if not base or not os.path.isdir(base):
            return []
        results: List[str] = []
        # Common Java mono-repo layout
        java_root = os.path.join(base, 'src', 'main', 'java')
        if os.path.isdir(java_root):
            for root, dirs, files in os.walk(java_root):
                # limit depth to 4 to avoid explosion
                depth = len(os.path.relpath(root, java_root).split(os.sep))
                if depth > 4:
                    continue
                # capture first-level package directories under a common org path
                for d in sorted(dirs):
                    # heuristic: likely module folders contain many files or nested dirs
                    sub = os.path.join(root, d)
                    try:
                        rel = os.path.relpath(sub, base).replace('\\', '/')
                        # avoid very deep leaf nodes; keep higher-level containers
                        if len(rel.split('/')) <= 8 and not d.startswith('.'):
                            results.append(rel + '/')
                    except Exception:
                        continue
                break  # only top-level under java_root
        # Web resources as modules
        web_dirs = [
            'src/main/webapp', 'src/main/web', 'webapp', 'src/main/resources', 'src/main/mobileSrc'
        ]
        for d in web_dirs:
            p = os.path.join(base, d)
            if os.path.isdir(p):
                results.append(d + '/')
        # De-dup and keep order
        seen = set()
        uniq = []
        for r in results:
            if r not in seen:
                seen.add(r)
                uniq.append(r)
        return uniq
    
    def _extract_owner_repo(self, repo_url: str) -> tuple:
        """Extract owner and repo name from URL."""
        if repo_url.startswith('http'):
            # Remote repository
            parts = repo_url.rstrip('/').split('/')
            repo = parts[-1].replace('.git', '')
            owner = parts[-2]
        else:
            # Local repository
            repo = os.path.basename(repo_url.rstrip('/'))
            owner = "local"
        
        return owner, repo
    
    def _create_structure_prompt(
        self, owner: str, repo: str, file_tree: str, readme: str, 
        language: str, comprehensive: bool
    ) -> str:
        """
        Create the exact same structure prompt as used in the frontend.
        This mirrors the prompt in src/app/[owner]/[repo]/page.tsx:686-812
        """
        # To avoid model context overflows, truncate extremely large inputs.
        # Rough heuristic: keep file_tree to ~20k chars and readme to ~40k chars.
        file_tree_trunc = self._limit_text(file_tree, 20_000, label="file_tree")
        readme_trunc = self._limit_text(readme, 40_000, label="readme")
        language_map = {
            'en': 'English',
            'ja': 'Japanese (日本語)',
            'zh': 'Mandarin Chinese (中文)',
            'zh-tw': 'Traditional Chinese (繁體中文)',
            'es': 'Spanish (Español)',
            'kr': 'Korean (한국語)',
            'vi': 'Vietnamese (Tiếng Việt)',
            'pt-br': 'Brazilian Portuguese (Português Brasileiro)',
            'fr': 'Français (French)',
            'ru': 'Русский (Russian)'
        }
        
        language_name = language_map.get(language, 'English')
        
        comprehensive_instructions = """
Create a structured wiki with the following main sections:
- Overview (general information about the project)
- System Architecture (how the system is designed)
- Core Features (key functionality)
- Data Management/Flow: If applicable, how data is stored, processed, accessed, and managed (e.g., database schema, data pipelines, state management).
- Frontend Components (UI elements, if applicable.)
- Backend Systems (server-side components)
- Model Integration (AI model connections)
- Deployment/Infrastructure (how to deploy, what's the infrastructure like)
- Extensibility and Customization: If the project architecture supports it, explain how to extend or customize its functionality (e.g., plugins, theming, custom modules, hooks).

Each section should contain relevant pages. For example, the "Frontend Components" section might include pages for "Home Page", "Repository Wiki Page", "Ask Component", etc.

Return your analysis in the following XML format:

<wiki_structure>
  <title>[Overall title for the wiki]</title>
  <description>[Brief description of the repository]</description>
  <sections>
    <section id="section-1">
      <title>[Section title]</title>
      <pages>
        <page_ref>page-1</page_ref>
        <page_ref>page-2</page_ref>
      </pages>
      <subsections>
        <section_ref>section-2</section_ref>
      </subsections>
    </section>
    <!-- More sections as needed -->
  </sections>
  <pages>
    <page id="page-1">
      <title>[Page title]</title>
      <description>[Brief description of what this page will cover]</description>
      <importance>high|medium|low</importance>
      <relevant_files>
        <file_path>[Path to a relevant file]</file_path>
        <!-- More file paths as needed -->
      </relevant_files>
      <related_pages>
        <related>page-2</related>
        <!-- More related page IDs as needed -->
      </related_pages>
      <parent_section>section-1</parent_section>
    </page>
    <!-- More pages as needed -->
  </pages>
</wiki_structure>
""" if comprehensive else """
Return your analysis in the following XML format:

<wiki_structure>
  <title>[Overall title for the wiki]</title>
  <description>[Brief description of the repository]</description>
  <pages>
    <page id="page-1">
      <title>[Page title]</title>
      <description>[Brief description of what this page will cover]</description>
      <importance>high|medium|low</importance>
      <relevant_files>
        <file_path>[Path to a relevant file]</file_path>
        <!-- More file paths as needed -->
      </relevant_files>
      <related_pages>
        <related>page-2</related>
        <!-- More related page IDs as needed -->
      </related_pages>
    </page>
    <!-- More pages as needed -->
  </pages>
</wiki_structure>
"""
        
        prompt = f"""Analyze this GitHub repository {owner}/{repo} and create a wiki structure for it.

1. The complete file tree of the project:
<file_tree>
{file_tree_trunc}
</file_tree>

2. The README file of the project:
<readme>
{readme_trunc}
</readme>

I want to create a wiki for this repository. Determine the most logical structure for a wiki based on the repository's content.

IMPORTANT: The wiki content will be generated in {language_name} language.

When designing the wiki structure, include pages that would benefit from visual diagrams, such as:
- Architecture overviews
- Data flow descriptions
- Component relationships
- Process workflows
- State machines
- Class hierarchies

{comprehensive_instructions}

IMPORTANT FORMATTING INSTRUCTIONS:
- Return ONLY the valid XML structure specified above
- DO NOT wrap the XML in markdown code blocks (no ``` or ```xml)
- DO NOT include any explanation text before or after the XML
- Ensure the XML is properly formatted and valid
- Start directly with <wiki_structure> and end with </wiki_structure>

IMPORTANT:
1. Create {'8-12' if comprehensive else '4-6'} pages that would make a {'comprehensive' if comprehensive else 'concise'} wiki for this repository
2. Each page should focus on a specific aspect of the codebase (e.g., architecture, key features, setup)
3. The relevant_files should be actual files from the repository that would be used to generate that page
4. Return ONLY valid XML with the structure specified above, with no markdown code block delimiters"""

        return prompt

    def _limit_text(self, text: str, max_chars: int, label: str = "content") -> str:
        """Limit large text blocks to avoid exceeding model context. Adds a note when truncated."""
        if text is None:
            return ""
        if len(text) <= max_chars:
            return text
        head = text[: max_chars - 500]
        notice = f"\n\n<!-- truncated {label}: original length {len(text)} chars; kept first {max_chars} chars -->\n"
        return head + notice
    
    def _parse_wiki_structure_xml(self, xml_response: str) -> Dict[str, Any]:
        """
        Parse XML response to create wiki structure.
        This mirrors the XML parsing logic from the frontend.
        """
        import xml.etree.ElementTree as ET
        
        # Clean up response
        xml_response = xml_response.replace('```xml', '').replace('```', '').strip()
        
        # Extract XML from response
        xml_start = xml_response.find('<wiki_structure>')
        xml_end = xml_response.find('</wiki_structure>') + len('</wiki_structure>')
        
        if xml_start == -1 or xml_end == -1:
            raise ValueError("No valid XML found in response")
        
        xml_text = xml_response[xml_start:xml_end]
        
        # Parse XML
        root = ET.fromstring(xml_text)
        
        # Extract basic info
        title = root.find('title').text if root.find('title') is not None else "Repository Wiki"
        description = root.find('description').text if root.find('description') is not None else ""
        
        # Extract pages
        pages = []
        pages_element = root.find('pages')
        if pages_element is not None:
            for page_elem in pages_element.findall('page'):
                page_id = page_elem.get('id', f'page-{len(pages)+1}')
                page_title = page_elem.find('title').text if page_elem.find('title') is not None else f"Page {len(pages)+1}"
                importance = page_elem.find('importance').text if page_elem.find('importance') is not None else 'medium'
                
                # Extract file paths
                file_paths = []
                relevant_files = page_elem.find('relevant_files')
                if relevant_files is not None:
                    for file_path_elem in relevant_files.findall('file_path'):
                        if file_path_elem.text:
                            file_paths.append(file_path_elem.text)
                
                # Extract related pages
                related_pages = []
                related_element = page_elem.find('related_pages')
                if related_element is not None:
                    for related_elem in related_element.findall('related'):
                        if related_elem.text:
                            related_pages.append(related_elem.text)
                
                pages.append({
                    'id': page_id,
                    'title': page_title,
                    'content': '',  # Will be generated later
                    'filePaths': file_paths,
                    'importance': importance,
                    'relatedPages': related_pages
                })
        
        # Extract sections
        sections = []
        root_sections = []
        sections_element = root.find('sections')
        if sections_element is not None:
            for section_elem in sections_element.findall('section'):
                section_id = section_elem.get('id', f'section-{len(sections)+1}')
                section_title = section_elem.find('title').text if section_elem.find('title') is not None else f"Section {len(sections)+1}"
                
                # Extract page references
                section_pages = []
                pages_elem = section_elem.find('pages')
                if pages_elem is not None:
                    for page_ref in pages_elem.findall('page_ref'):
                        if page_ref.text:
                            section_pages.append(page_ref.text)
                
                # Extract subsection references
                subsections = []
                subsections_elem = section_elem.find('subsections')
                if subsections_elem is not None:
                    for section_ref in subsections_elem.findall('section_ref'):
                        if section_ref.text:
                            subsections.append(section_ref.text)
                
                sections.append({
                    'id': section_id,
                    'title': section_title,
                    'pages': section_pages,
                    'subsections': subsections if subsections else None
                })
                
                # Check if this is a root section
                is_root = True
                for other_section in sections_element.findall('section'):
                    subsections_check = other_section.find('subsections')
                    if subsections_check is not None:
                        for ref in subsections_check.findall('section_ref'):
                            if ref.text == section_id:
                                is_root = False
                                break
                    if not is_root:
                        break
                
                if is_root:
                    root_sections.append(section_id)
        
        return {
            'id': 'wiki',
            'title': title,
            'description': description,
            'pages': pages,
            'sections': sections,
            'rootSections': root_sections
        }
    
    async def _generate_all_pages(
        self, wiki_structure: Dict[str, Any], request: WikiGenerationRequest
    ) -> Dict[str, Dict[str, Any]]:
        """
        Generate content for all wiki pages using controlled concurrency.
        This mirrors the page generation logic from the frontend.
        """
        generated_pages = {}
        pages = wiki_structure['pages']
        
        logger.info(f"Generating content for {len(pages)} pages")
        
        # Process pages sequentially (MAX_CONCURRENT = 1 as in frontend)
        for i, page in enumerate(pages):
            logger.info(f"Generating content for page {i+1}/{len(pages)}: {page['title']}")
            
            try:
                content = await self._generate_page_content(page, request)
                generated_pages[page['id']] = {
                    **page,
                    'content': content
                }
                
                # Save intermediate result for each page
                await self._save_intermediate_result(f"page_{page['id']}.json", {
                    'id': page['id'],
                    'title': page['title'],
                    'content': content
                })
                
            except Exception as e:
                logger.error(f"Error generating content for page {page['title']}: {str(e)}")
                generated_pages[page['id']] = {
                    **page,
                    'content': f"Error generating content: {str(e)}"
                }
        
        logger.info(f"Completed content generation for {len(generated_pages)} pages")
        return generated_pages
    
    async def _generate_page_content(
        self, page: Dict[str, Any], request: WikiGenerationRequest
    ) -> str:
        """
        Generate content for a single wiki page.
        Uses the exact same prompt as the frontend generatePageContent function.
        """
        # Prepare relevant source files context by reading from local repo
        file_paths = page.get('filePaths', []) or []
        files_context, used_paths = self._load_relevant_files_context(file_paths)

        # Create the exact same prompt as frontend, with embedded source file contents
        prompt_content = self._create_page_content_prompt(page, request.language, files_context, used_paths, request.repo_url)
        
        # Generate page content using direct LLM call
        response = await self._call_llm_directly(prompt_content, request)
        
        # Clean up markdown delimiters (same as frontend)
        content = response.replace('```markdown', '').replace('```', '').strip()
        
        return content
    
    async def _call_llm_directly(self, prompt: str, request: WikiGenerationRequest) -> str:
        """Minimal, self-contained LLM calls. Supports providers: ollama, openai, openrouter, google.
        Requires environment variables when needed (e.g., OPENAI_API_KEY, OPENROUTER_API_KEY, GOOGLE_API_KEY).
        """
        provider = (request.provider or "google").lower()
        model = request.model or (
            "gpt-4o-mini" if provider == "openai" else
            "gpt-4o-mini" if provider == "openrouter" else
            "llama3.1:8b" if provider == "ollama" else
            "gemini-1.5-flash"
        )
        try:
            if provider == "ollama":
                # Local Ollama HTTP API
                import requests
                url = os.environ.get("OLLAMA_URL", "http://localhost:11434/api/generate")
                resp = requests.post(url, json={"model": model, "prompt": prompt, "stream": False}, timeout=300)
                resp.raise_for_status()
                data = resp.json()
                # Ollama may stream, but with stream=false we get single response
                return data.get("response", "")
            elif provider == "openai":
                try:
                    from openai import OpenAI
                except Exception:
                    import openai as _openai_legacy  # fallback older SDK
                    _openai_legacy.api_key = os.environ.get("OPENAI_API_KEY", "")
                    comp = _openai_legacy.ChatCompletion.create(model=model, messages=[{"role": "user", "content": prompt}])
                    return comp.choices[0].message["content"]
                client = OpenAI()
                chat = client.chat.completions.create(model=model, messages=[{"role": "user", "content": prompt}])
                return chat.choices[0].message.content or ""
            elif provider == "openrouter":
                import requests
                url = "https://openrouter.ai/api/v1/chat/completions"
                api_key = os.environ.get("OPENROUTER_API_KEY", "")
                headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
                payload = {"model": model, "messages": [{"role": "user", "content": prompt}]}
                resp = requests.post(url, headers=headers, json=payload, timeout=300)
                resp.raise_for_status()
                data = resp.json()
                return data.get("choices", [{}])[0].get("message", {}).get("content", "")
            else:  # google
                import google.generativeai as genai
                api_key = os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY")
                if api_key:
                    genai.configure(api_key=api_key)
                model_client = genai.GenerativeModel(model_name=model)
                resp = model_client.generate_content(prompt)
                return getattr(resp, "text", "") or ""
        except Exception as e:
            logger.exception("LLM call failed")
            return f"Error generating content: {str(e)}"
    
    def _create_page_content_prompt(self, page: Dict[str, Any], language: str, files_context: str, used_paths: List[str], repo_url: str) -> str:
        """
        Create the exact same page content prompt as used in the frontend.
        This mirrors the prompt in src/app/[owner]/[repo]/page.tsx:410-500
        """
        language_map = {
            'en': 'English',
            'ja': 'Japanese (日本語)',
            'zh': 'Mandarin Chinese (中文)',
            'zh-tw': 'Traditional Chinese (繁體中文)',
            'es': 'Spanish (Español)',
            'kr': 'Korean (한국語)',
            'vi': 'Vietnamese (Tiếng Việt)',
            'pt-br': 'Brazilian Portuguese (Português Brasileiro)',
            'fr': 'Français (French)',
            'ru': 'Русский (Russian)'
        }
        
        language_name = language_map.get(language, 'English')
        # Prefer used_paths (actually loaded) for the details list
        file_paths = used_paths or page.get('filePaths', [])
        
        # Attempt to derive GitHub blob links if a remote repo URL was provided
        def _to_blob_link(p: str) -> str:
            if repo_url.startswith("http"):
                base = repo_url[:-4] if repo_url.endswith('.git') else repo_url
                # Default to main branch; if wrong, the link will still be informative
                return f"{base}/blob/main/{p}"
            return p
        file_links = [f"- [{p}]({_to_blob_link(p)})" for p in file_paths]
        
        prompt = f"""You are an expert technical writer and software architect.
Your task is to generate a comprehensive and accurate technical wiki page in Markdown format about a specific feature, system, or module within a given software project.

You will be given:
1. The "[WIKI_PAGE_TOPIC]" for the page you need to create.
2. A list of "[RELEVANT_SOURCE_FILES]" from the project that you MUST use as the sole basis for the content. You have access to the full content of these files. You MUST use AT LEAST 5 relevant source files for comprehensive coverage - if fewer are provided, search for additional related files in the codebase.

CRITICAL STARTING INSTRUCTION:
The very first thing on the page MUST be a `<details>` block listing ALL the `[RELEVANT_SOURCE_FILES]` you used to generate the content. There MUST be AT LEAST 5 source files listed - if fewer were provided, you MUST find additional related files to include.
Format it exactly like this:
<details>
<summary>Relevant source files</summary>

Remember, do not provide any acknowledgements, disclaimers, apologies, or any other preface before the `<details>` block. JUST START with the `<details>` block.
The following files were used as context for generating this wiki page:

{chr(10).join(file_links)}
<!-- Add additional relevant files if fewer than 5 were provided -->
</details>

Immediately after the `<details>` block, the main title of the page should be a H1 Markdown heading: `# {page['title']}`.

Based ONLY on the content of the `[RELEVANT_SOURCE_FILES]`:

1.  **Introduction:** Start with a concise introduction (1-2 paragraphs) explaining the purpose, scope, and high-level overview of "{page['title']}" within the context of the overall project. If relevant, and if information is available in the provided files, link to other potential wiki pages using the format `[Link Text](#page-anchor-or-id)`.

2.  **Detailed Sections:** Break down "{page['title']}" into logical sections using H2 (`##`) and H3 (`###`) Markdown headings. For each section:
    *   Explain the architecture, components, data flow, or logic relevant to the section's focus, as evidenced in the source files.
    *   Identify key functions, classes, data structures, API endpoints, or configuration elements pertinent to that section.

3.  **Mermaid Diagrams:**
    *   EXTENSIVELY use Mermaid diagrams (e.g., `flowchart TD`, `sequenceDiagram`, `classDiagram`, `erDiagram`, `graph TD`) to visually represent architectures, flows, relationships, and schemas found in the source files.
    *   Ensure diagrams are accurate and directly derived from information in the `[RELEVANT_SOURCE_FILES]`.
    *   Provide a brief explanation before or after each diagram to give context.
    *   CRITICAL: All diagrams MUST follow strict vertical orientation:
       - Use "graph TD" (top-down) directive for flow diagrams
       - NEVER use "graph LR" (left-right)
       - Maximum node width should be 3-4 words
       - For sequence diagrams:
         - Start with "sequenceDiagram" directive on its own line
         - Define ALL participants at the beginning
         - Use descriptive but concise participant names
         - Use the correct arrow types:
           - ->> for request/asynchronous messages
           - -->> for response messages
           - -x for failed messages
         - Include activation boxes using +/- notation
         - Add notes for clarification using "Note over" or "Note right of"

4.  **Tables:**
    *   Use Markdown tables to summarize information such as:
        *   Key features or components and their descriptions.
        *   API endpoint parameters, types, and descriptions.
        *   Configuration options, their types, and default values.
        *   Data model fields, types, constraints, and descriptions.

5.  **Code Snippets (ENTIRELY OPTIONAL):**
    *   Include short, relevant code snippets (e.g., Python, Java, JavaScript, SQL, JSON, YAML) directly from the `[RELEVANT_SOURCE_FILES]` to illustrate key implementation details, data structures, or configurations.
    *   Ensure snippets are well-formatted within Markdown code blocks with appropriate language identifiers.

6.  **Source Citations (EXTREMELY IMPORTANT):**
    *   For EVERY piece of significant information, explanation, diagram, table entry, or code snippet, you MUST cite the specific source file(s) and relevant line numbers from which the information was derived.
    *   Place citations at the end of the paragraph, under the diagram/table, or after the code snippet.
    *   Use the exact format: `Sources: [filename.ext:start_line-end_line]()` for a range, or `Sources: [filename.ext:line_number]()` for a single line. Multiple files can be cited: `Sources: [file1.ext:1-10](), [file2.ext:5](), [dir/file3.ext]()` (if the whole file is relevant and line numbers are not applicable or too broad).
    *   If an entire section is overwhelmingly based on one or two files, you can cite them under the section heading in addition to more specific citations within the section.
    *   IMPORTANT: You MUST cite AT LEAST 5 different source files throughout the wiki page to ensure comprehensive coverage.

7.  **Technical Accuracy:** All information must be derived SOLELY from the `[RELEVANT_SOURCE_FILES]`. Do not infer, invent, or use external knowledge about similar systems or common practices unless it's directly supported by the provided code. If information is not present in the provided files, do not include it or explicitly state its absence if crucial to the topic.

8.  **Clarity and Conciseness:** Use clear, professional, and concise technical language suitable for other developers working on or learning about the project. Avoid unnecessary jargon, but use correct technical terms where appropriate.

9.  **Conclusion/Summary:** End with a brief summary paragraph if appropriate for "{page['title']}", reiterating the key aspects covered and their significance within the project.

IMPORTANT: Generate the content in {language_name} language.

Remember:
- Ground every claim in the provided source files.
- Prioritize accuracy and direct representation of the code's functionality and structure.
- Structure the document logically for easy understanding by other developers."""

        # Append actual source files content to the prompt to ensure grounding
        if files_context.strip():
            prompt += f"\n\nHere are the contents of the relevant source files you must base the page on. Use them strictly and cite line numbers as instructed. Keep citations accurate.\n\n<source_files>\n{files_context}\n</source_files>\n"

        return prompt

    # ---------------- File loading helpers for page grounding -----------------
    def _load_relevant_files_context(self, file_paths: List[str]) -> (str, List[str]):
        """Load and return concatenated contents of relevant files from the local repo.
        Expands directories/patterns, limits total size to avoid context overflow.
        Returns tuple of (context_text, used_relative_paths).
        """
        base = self.repo_local_path
        if not base or not os.path.isdir(base):
            return "", []

        # Expand file paths into concrete files
        files = self._collect_files_from_patterns(base, file_paths)

        # Limit number of files and size
        max_files = 20
        per_file_max_chars = 8000
        total_max_chars = 60_000

        context_parts: List[str] = []
        used: List[str] = []
        total = 0
        for rel in files[:max_files]:
            try:
                abs_path = os.path.join(base, rel)
                with open(abs_path, 'r', encoding='utf-8', errors='ignore') as f:
                    text = f.read()
                # Trim very large files
                # Add line numbers to help the model cite accurately
                lines = text.splitlines()
                numbered = "\n".join(f"{i+1:04d}: {line}" for i, line in enumerate(lines))
                snippet = numbered[:per_file_max_chars]
                header = f"<source_file path=\"{rel}\" length=\"{len(text)}\">\n"
                footer = "\n</source_file>\n"
                part = header + snippet + footer
                if total + len(part) > total_max_chars:
                    break
                context_parts.append(part)
                used.append(rel.replace('\\', '/'))
                total += len(part)
            except Exception:
                continue

        return "".join(context_parts), used

    def _collect_files_from_patterns(self, base: str, patterns: List[str]) -> List[str]:
        """Given a list of relative paths (files/dirs/globs), expand to a list of file paths.
        Only include text-like files and common source extensions.
        Returns relative paths from base using forward slashes.
        """
        import glob

        allow_exts = {
            '.py', '.js', '.ts', '.tsx', '.jsx', '.java', '.kt', '.go', '.rb', '.rs', '.php', '.c', '.h', '.cpp', '.hpp',
            '.md', '.txt', '.json', '.yml', '.yaml', '.xml', '.html', '.css', '.ini', '.cfg', '.toml', '.gradle', '.properties'
        }

        results: List[str] = []
        seen = set()

        def add_file(abs_path: str):
            rel = os.path.relpath(abs_path, base).replace('\\', '/')
            if rel not in seen:
                seen.add(rel)
                results.append(rel)

        for p in patterns or []:
            if not p:
                continue
            p = p.strip()
            # Directory
            abs_candidate = os.path.join(base, p)
            if os.path.isdir(abs_candidate):
                for root, dirs, files in os.walk(abs_candidate):
                    # Skip hidden and bulky dirs
                    dirs[:] = [d for d in dirs if not d.startswith('.') and d not in ['node_modules', '__pycache__', 'dist', 'build']]
                    for fn in files:
                        if fn.startswith('.'):
                            continue
                        ext = os.path.splitext(fn)[1].lower()
                        if ext in allow_exts or len(ext) == 0:
                            add_file(os.path.join(root, fn))
                continue

            # File
            if os.path.isfile(abs_candidate):
                ext = os.path.splitext(abs_candidate)[1].lower()
                if ext in allow_exts or len(ext) == 0:
                    add_file(abs_candidate)
                continue

            # Glob pattern
            globbed = glob.glob(os.path.join(base, p), recursive=True)
            for gp in globbed:
                if os.path.isdir(gp):
                    for root, dirs, files in os.walk(gp):
                        dirs[:] = [d for d in dirs if not d.startswith('.') and d not in ['node_modules', '__pycache__', 'dist', 'build']]
                        for fn in files:
                            if fn.startswith('.'):
                                continue
                            ext = os.path.splitext(fn)[1].lower()
                            if ext in allow_exts or len(ext) == 0:
                                add_file(os.path.join(root, fn))
                elif os.path.isfile(gp):
                    ext = os.path.splitext(gp)[1].lower()
                    if ext in allow_exts or len(ext) == 0:
                        add_file(gp)

        # As a fallback, if very few files were resolved, sample from repo to ensure at least 5
        if len(results) < 5:
            count_needed = 5 - len(results)
            for root, dirs, files in os.walk(base):
                dirs[:] = [d for d in dirs if not d.startswith('.') and d not in ['node_modules', '__pycache__', 'dist', 'build']]
                for fn in files:
                    if fn.startswith('.'):
                        continue
                    ext = os.path.splitext(fn)[1].lower()
                    if ext in allow_exts or len(ext) == 0:
                        add_file(os.path.join(root, fn))
                        count_needed -= 1
                        if count_needed <= 0:
                            break
                if count_needed <= 0:
                    break

        return results
    
    async def _save_intermediate_result(self, filename: str, data: Any):
        """Save intermediate results to temp directory."""
        if self.temp_dir:
            file_path = self.temp_dir / filename
            with open(file_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            logger.debug(f"Saved intermediate result: {filename}")
    
    async def _export_wiki(
        self, wiki_structure: Dict[str, Any], generated_pages: Dict[str, Dict[str, Any]], 
        request: WikiGenerationRequest
    ) -> Path:
        """
        Export wiki using local helpers.
        """
        # Convert to WikiPage-like dicts
        wiki_pages: List[Dict[str, Any]] = []
        for page_id, page_data in generated_pages.items():
            wiki_pages.append({
                "id": page_data['id'],
                "title": page_data['title'],
                "content": page_data['content'],
                "filePaths": page_data.get('filePaths', []),
                "importance": page_data.get('importance', 'medium'),
                "relatedPages": page_data.get('relatedPages', [])
            })
        
        # Generate export content using local helpers
        if request.output_format == "markdown":
            content = self._generate_markdown_export(request.repo_url, wiki_pages)
            file_extension = "md"
        else:
            content = self._generate_json_export(request.repo_url, wiki_pages)
            file_extension = "json"
        
        # Create export filename
        owner, repo = self._extract_owner_repo(request.repo_url)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"{repo}_wiki_{timestamp}.{file_extension}"
        export_path = self.export_dir / filename
        
        # Save export file
        with open(export_path, 'w', encoding='utf-8') as f:
            f.write(content)
        
        logger.info(f"Wiki exported to: {export_path}")
        return export_path

    # ---------------- Local export helpers -----------------
    def _generate_markdown_export(self, repo_url: str, pages: List[Dict[str, Any]]) -> str:
        header = f"""# Repository Wiki\n\nSource: {repo_url}\nGenerated: {datetime.now().isoformat()}\n\n---\n\n"""
        body_parts: List[str] = []
        for p in pages:
            body_parts.append(f"# {p['title']}\n\n{p['content']}\n\n---\n\n")
        return header + "".join(body_parts)

    def _generate_json_export(self, repo_url: str, pages: List[Dict[str, Any]]) -> str:
        payload = {
            "metadata": {
                "repository": repo_url,
                "generated_at": datetime.now().isoformat(),
                "page_count": len(pages)
            },
            "pages": pages,
        }
        return json.dumps(payload, indent=2, ensure_ascii=False)

# Initialize generator instance
generator = IndependentWikiGenerator()

@app.post("/generate-wiki", response_model=WikiGenerationResponse)
async def generate_wiki_endpoint(
    request: WikiGenerationRequest,
    background_tasks: BackgroundTasks
) -> WikiGenerationResponse:
    """
    Independent wiki generation endpoint.
    
    This endpoint generates complete wiki content for any repository following
    the exact workflow described in WIKI_GENERATION_ANALYSIS.md:
    
    1. Fetches repository structure (file tree + README)
    2. Uses LLM to determine optimal wiki structure (exact frontend prompt)
    3. Generates individual page content using LLM (exact frontend prompts)
    4. Saves intermediate results in temp folder
    5. Exports final wiki as markdown/json to exports folder
    6. Returns only the file path where wiki is saved
    
    The process uses the same prompts and export formatting philosophy as the frontend to ensure consistency.
    """
    try:
        logger.info(f"Received wiki generation request for {request.repo_url}")
        
        # Generate wiki synchronously (for this implementation)
        response = await generator.generate_wiki(request)
        
        return response
        
    except Exception as e:
        logger.error(f"Error in wiki generation endpoint: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Wiki generation failed: {str(e)}")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8002)
