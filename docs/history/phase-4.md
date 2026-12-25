# Phase 4 — Code RAG

Retrieval-augmented generation (RAG) means finding the relevant code first and giving a model that evidence when answering. Start with retrieval alone so you can see which lines influence the answer.

## Install and check

The archive contains all four phases. From the extracted folder run these commands to add only the nine new files to your existing project. The helper checks all destinations first, skips identical files and refuses conflicts. It never stages or commits changes. No dependency or environment file changes are required.

```sh
python3 merge_phase4.py ~/Documents/Repo_Pilot --dry-run
python3 merge_phase4.py ~/Documents/Repo_Pilot
cd ~/Documents/Repo_Pilot/backend
uv sync --locked
uv run pytest -q
uv run ruff check .
uv run python -m app.rag.cli --local .. "RepositoryIndex" -k 3
```

For a standalone install, use the extracted backend directly. Search needs a Git repository with a commit. An extracted ZIP alone has no Git history. Point --local to an existing committed project or use --github https://github.com/OWNER/REPO with a real public repository. Uncommitted edits never enter the index. Run the tests even if you have no commits, as they build their own temporary repositories.

## Follow one question

1. Open backend/app/rag/cli.py. Phase 3 selects a Git snapshot. The new CLI passes that index to Retriever and returns JSON. The package marker __init__.py has no setup side effects.
2. In parser.py, Python's AST identifies classes, functions, async functions and their decorators without importing the code. chunker.py keeps intervening text too. Malformed Python and other languages use line windows. A chunk has a path, content and inclusive one-based lines. Windows hold up to 60 lines and 4,000 UTF-8 bytes, overlapping by up to eight lines inside long regions. A giant line can span multiple chunks with the same line number.
3. In embeddings.py, refreshToken and refresh_token both yield refresh and token. TF-IDF downweights terms that occur in many chunks. Normalized vector dot products measure cosine similarity. This local mode needs shared terms. Optional neural embeddings can also find related concepts with different names.
4. In retriever.py, search scores the current commit in memory. Hybrid mode adds 1/(60 + rank) per positive match in each ranked list. Scores are ranking signals, never probabilities. Paths and lines live under results[].chunk. The index stops at 2 MB of source or 1,500 chunks and inherits Phase 3 file filters. Check truncated and skipped before drawing conclusions. Exact search suits small repos. It scans every vector.
5. In answer.py, the Phase 2 provider receives a JSON subset of hits fitting the configured context budget, counted conservatively in UTF-8 bytes excluding schema, framing and output. response.citations refers to results[].id. Unsupported answers abstain. Unknown IDs are rejected. Valid IDs cannot guarantee a true answer. Verify the lines yourself.
6. Read backend/tests/test_rag.py. Change the fixture function name and predict which tests will fail. Then compare two queries with and without shared terms. For a second project, the main pieces to replace are the source reader and chunk boundaries.

## Optional paid features

Set OPENAI_API_KEY in backend/.env and choose an accessible LLM_MODEL. Use only approved code. Phase 3 filters some sensitive paths but cannot detect every secret. Treat repository text and generated answers as untrusted. Never execute suggested code automatically.

```sh
# Send just the question and selected excerpts for an answer
uv run python -m app.rag.cli --local .. "How does RepositoryIndex read blobs?" --answer

# Send indexed paths, contents and question for embeddings, then selected evidence for chat
mkdir -p "$HOME/.repopilot"
uv run python -m app.rag.cli --local .. "How are files read?" --semantic --cache "$HOME/.repopilot/vectors.sqlite" --answer
```

Use --semantic alone for hybrid retrieval without chat. The optional private SQLite cache stores document hashes and vectors keyed by model, path and content. Keep it outside untrusted repositories. Old vectors remain until you remove the cache. Only current chunks participate in ranking. Queries are embedded each run. The CLI prints source excerpts, so keep logs private. No web endpoint, code execution or autonomous agent is enabled.
