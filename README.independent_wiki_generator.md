# Independent Wiki Generator API

File: `repo-analyzer-api/independent_wiki_generator.py`

This module exposes a standalone FastAPI service that clones/reads a repository, determines a wiki structure via an LLM, generates page content grounded in source files, and exports the result as Markdown or JSON. It mirrors the DeepWiki frontend flow and enhances it to embed actual file contents for accurate citations.

## Top-level components

- **FastAPI app**: `app = FastAPI(title=..., description=...)`
- **Models**:
  - `WikiGenerationRequest`:
    - `repo_url: str` – repository URL or local path
    - `repo_type: str = "github"` – `github|gitlab|bitbucket|local`
    - `token: Optional[str]` – HTTPS token for private repos
    - `provider: str = "google"` – LLM provider (`google|openai|openrouter|ollama`)
    - `model: Optional[str]` – model name override
    - `language: str = "en"` – page language
    - `comprehensive: bool = True` – structure depth (more/less pages)
    - `output_format: "markdown"|"json" = "markdown"`
    - `excluded_dirs/files`, `included_dirs/files` – currently not enforced in file collection
  - `WikiGenerationResponse`:
    - `success: bool`
    - `message: str`
    - `export_path: Optional[str]` – export file path
    - `metadata: Optional[Dict[str, Any]]` – run info (provider, model, etc.)

- **Service singletons**:
  - `generator = IndependentWikiGenerator()`

- **Endpoints**:
  - `POST /generate-wiki` → `generate_wiki_endpoint()`
    - Sample CURL - curl -X 'POST' \
  'http://localhost:8000/generate-wiki' \
  -H 'accept: application/json' \
  -H 'Content-Type: application/json' \
  -d '{
  "repo_url": "https://github.com/rutvirajesh/CampusCafeWeb",
  "repo_type": "github",
  "provider": "openai",
  "language": "en",
  "comprehensive": true,
  "output_format": "json"
}'
    - Output - {
    "success": true,
    "message": "Wiki generated successfully with 13 pages",
    "export_path": "/home/rutvi/Documents/deepwiki-repo-analyzer/exports/CampusCafeWeb_wiki_20250827_142353.json",
    "metadata": {
      "generation_timestamp": "2025-08-27T14:23:53.343274",
      "total_pages": 13,
      "repo_url": "https://github.com/rutvirajesh/CampusCafeWeb",
      "repo_type": "github",
      "language": "en",
      "comprehensive": true,
      "provider": "openai",
      "model": null,
      "export_format": "json"
    }
  }


## Request lifecycle: /generate-wiki

Function: `generate_wiki_endpoint(request: WikiGenerationRequest, background_tasks: BackgroundTasks) -> WikiGenerationResponse`

- Validated by Pydantic.
- Calls `generator.generate_wiki(request)` synchronously.
- Returns the response or HTTP 500 on exceptions.

## Core flow: `IndependentWikiGenerator.generate_wiki()`

1. **Create temp dir** for intermediates via `tempfile.mkdtemp()` and store in `self.temp_dir`.
2. **Fetch repository structure** via `_fetch_repository_structure(request)` returning:
   - `file_tree`: newline-joined list of repo files
   - `readme`: README content (if any)
   - Also sets `self.repo_local_path` to either cloned path or local path.
3. **Determine wiki structure** via `_determine_wiki_structure(repo_data, request)`:
   - Extracts owner/repo using `_extract_owner_repo(repo_url)`.
   - Builds a strict XML prompt with `_create_structure_prompt(owner, repo, file_tree, readme, language, comprehensive)` (with truncation for very large inputs).
   - Calls the LLM using `_call_llm_directly(prompt, request)`.
   - Parses the returned XML using `_parse_wiki_structure_xml(xml_text)` into a dict with fields `id`, `title`, `description`, `pages`, `sections`, `rootSections`.
4. **Ensure DeepWiki-like core pages** using `_ensure_core_pages(wiki_structure)`:
   - Adds a top-level "Project Summary" page populated with repo-level files (`README.md`, `pom.xml`, `build.xml`, `Jenkinsfile`, `applicationContext-*.xml`, etc.) if missing.
   - Adds a "Key Modules" page listing module directories from `_scan_module_directories()` if missing.
5. **Generate page content** via `_generate_all_pages(wiki_structure, request)`:
   - Iterates pages sequentially (frontend parity).
   - For each page, `_generate_page_content(page, request)`:
     - Resolves and reads relevant files `_load_relevant_files_context(page['filePaths']) -> (files_context, used_paths)`:
       - Expands directories/globs into concrete files via `_collect_files_from_patterns(base, patterns)`.
       - Limits: up to 20 files, 8k chars per file, 60k total.
       - Adds line numbers to facilitate accurate citations.
       - Ensures at least 5 files by sampling from the repo if needed.
     - Builds prompt `_create_page_content_prompt(page, language, files_context, used_paths, repo_url)`:
       - Starts with a `<details>` block listing the actual files used.
       - Generates GitHub blob links for remote repos.
       - Appends a `<source_files>` section with the embedded contents (line-numbered) to ground the LLM.
       - Instructs strict, line-referenced citations and top-down Mermaid diagrams.
     - Calls the LLM via `_call_llm_directly(...)` and returns cleaned markdown content.
   - Saves intermediate page JSON to `self.temp_dir`.
6. **Export** via `_export_wiki(wiki_structure, generated_pages, request)`:
   - Builds a list of page dicts (`id`, `title`, `content`, `filePaths`, `importance`, `relatedPages`).
   - If `output_format == "markdown"`: `_generate_markdown_export(repo_url, pages)`.
   - Else JSON: `_generate_json_export(repo_url, pages)` returning:
     - `metadata.repository`
     - `metadata.generated_at`
     - `metadata.page_count`
     - `pages` array
   - Writes to `repo-analyzer-api/exports/<repo>_wiki_<timestamp>.{md|json}`.
7. **Response metadata** is assembled and returned.
8. **Cleanup** removes `self.temp_dir` in `finally`.

## Key helper functions

- `__init__(self)` – Creates export dir, initializes `repo_local_path`.
- `_clone_repo(repo_url, dest, token)` – `git clone --depth 1`, injects token into HTTPS URL if provided.
- `_get_local_file_tree(path)` – Walks directory while skipping bulky/hidden dirs; returns sorted newline-joined file list.
- `_get_local_readme(path)` – Reads first found README variant.
- `_extract_owner_repo(repo_url)` – Parses remote URL; for local, owner defaults to `"local"`.
- `_create_structure_prompt(owner, repo, file_tree, readme, language, comprehensive)` – Builds strict XML prompt with truncation.
- `_parse_wiki_structure_xml(xml_response)` – Cleans code fences and parses `<wiki_structure>...</wiki_structure>`.
- `_ensure_core_pages(wiki_structure)` – Inserts "Project Summary" and "Key Modules" with curated `filePaths` when missing.
- `_scan_module_directories()` – Scans `src/main/java/` and selected resource/web directories to list module-like directories.
- `_generate_all_pages(wiki_structure, request)` – Sequential per-page generation.
- `_generate_page_content(page, request)` – Embeds file contents and constructs content prompt, calls LLM.
- `_load_relevant_files_context(file_paths)` – Resolves files, line-numbers content, truncates; returns concatenated `<source_file>` blocks and list of used paths.
- `_collect_files_from_patterns(base, patterns)` – Expands dirs and glob patterns; filters to text/source-like files; fallback sampling to ensure >= 5 files.
- `_create_page_content_prompt(page, language, files_context, used_paths, repo_url)` – Content instructions, citations, Mermaid rules, appended sources, blob links.
- `_call_llm_directly(prompt, request)` – Providers:
  - `ollama`: POST to OLLAMA_URL `/api/generate`
  - `openai`: modern client or legacy fallback
  - `openrouter`: POST to `https://openrouter.ai/api/v1/chat/completions`
  - `google`: `google.generativeai` `generate_content`
- `_export_wiki(...)` – Writes final export.
- `_generate_markdown_export(...)` – Concatenates markdown with repo header.
- `_generate_json_export(...)` – `{"metadata": {...}, "pages": [...]}`.

## Error handling and logging

- Uses Python `logging` for info/error.
- `generate_wiki()` wraps the entire run in try/except/finally and returns a `WikiGenerationResponse` on failure instead of crashing.
- `_call_llm_directly` catches exceptions and returns an error string so page generation continues.
- Git errors raise `RuntimeError` with stderr text.

## Environment and configuration

- `.env` autoload: tries CWD and project root using `python-dotenv` if installed.
- Required API keys by provider:
  - OpenAI: `OPENAI_API_KEY`
  - Google: `GOOGLE_API_KEY` or `GEMINI_API_KEY`
  - OpenRouter: `OPENROUTER_API_KEY`
  - Ollama: `OLLAMA_URL` (defaults to `http://localhost:11434`)
- Default model selection:
  - OpenAI/OpenRouter: `gpt-4o-mini`
  - Ollama: `llama3.1:8b`
  - Google: `gemini-1.5-flash`

## Running the service

- Run directly (the module has a main guard):

```bash
python repo-analyzer-api/independent_wiki_generator.py
# or
uvicorn repo-analyzer-api.independent_wiki_generator:app --host 0.0.0.0 --port 8002
```

- POST a request:

```bash
curl -X POST http://localhost:8002/generate-wiki \
  -H 'Content-Type: application/json' \
  -d '{
    "repo_url": "https://github.com/<owner>/<repo>",
    "repo_type": "github",
    "output_format": "json",
    "provider": "google",
    "language": "en",
    "comprehensive": true
  }'
```

The output file will appear under `repo-analyzer-api/exports/` with a timestamped filename.

## Sequence overview

```mermaid
sequenceDiagram
  participant C as Client
  participant API as FastAPI /generate-wiki
  participant G as IndependentWikiGenerator
  participant LLM as Model Provider
  participant FS as Filesystem

  C->>API: POST /generate-wiki (WikiGenerationRequest)
  API->>G: generate_wiki(request)
  G->>FS: create temp dir
  G->>FS: clone/read repo (set repo_local_path)
  G->>LLM: determine structure (file tree + README)
  LLM-->>G: XML wiki_structure
  G->>G: _ensure_core_pages(wiki_structure)
  loop for each page
    G->>FS: read relevant files (expand patterns)
    G->>LLM: generate page content (prompt + embedded sources)
    LLM-->>G: markdown content
    G->>FS: save page intermediate
  end
  G->>FS: write export (md/json with metadata)
  G-->>API: WikiGenerationResponse(export_path)
  API-->>C: 200 OK + response
```

## Notes and caveats

- **Token limits**: Caps per-file and total embedded content to prevent LLM context overflows.
- **Default branch**: Blob links default to `main`. To fully match repos with other default branches, add branch detection (e.g., from `.git/HEAD`).
- **Coverage**: If `filePaths` are sparse, fallback sampling guarantees at least five files for better grounding and citations.
