# Architecture
Phase 1: API router -> application settings and health schema. Lifespan manages readiness; domain exceptions map to sanitized HTTP errors.
Phase 2: CLI -> prompt loader -> context builder -> provider protocol -> OpenAI adapter. Structured outputs are validated with Pydantic. Tool execution is bounded and allowlisted. No untrusted code runs.
Later phases add repository tools, retrieval, LangGraph orchestration, sandbox, persistence and React frontend. Keep credentials in environment variables. Never log raw model inputs or secrets by default.

## Repository intelligence (Phase 3)

`repository.github` acquires a temporary bare Git repository; `repository.index` reads a pinned commit's regular blobs and exposes deterministic metadata, literal search and Python symbols. `tools.repository_tools` binds operations to a specific index. `repository.cli` is the local entry point. No repository content is executed or passed to an LLM in this phase.
