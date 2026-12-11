# RepoPilot — Phases 1 and 2

Cumulative replacement for the earlier prototype. Keep the prototype separately if desired.

## Run locally
Install uv (https://docs.astral.sh/uv/). From this directory:

```sh
cd backend
uv sync
cp .env.example .env
uv run uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/docs. Health works without an API key.
For Phase 2 set OPENAI_API_KEY in backend/.env and choose an accessible LLM_MODEL.

```sh
uv run python -m app.llm.demo "Investigate expired authentication tokens"
uv run python -m app.llm.demo --tool "Look up the health capability"
uv run pytest -v
uv run pytest --cov=app --cov-report=term-missing
```

LLM calls cost money. The demo is local CLI only; no unauthenticated paid model endpoint. Tool calling uses a static allowlisted catalog, not repository access. Token budgeting estimates text tokens, not exact provider overhead. Reserve additional space for output and message/schema overhead when choosing a budget. No LangGraph, repository cloning, RAG, database or frontend yet. Provider calls require live verification. Commit uv.lock after uv sync; CI currently resolves dependencies because no lockfile was generated here.

## Phase 3 — Repository Intelligence

See [Phase 3 guide](docs/phase-3.md) for local CLI usage, security boundaries and verification. The earlier statement about no repository cloning applies to Phase 2 only. The supplied lockfile is retained unchanged.
