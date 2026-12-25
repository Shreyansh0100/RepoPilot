# Phase 3: Repository Intelligence

Local CLI and reusable Python tools. No new dependencies or changes to existing application code. Git 2.x required. Public GitHub HTTPS default branch only; local input must be a trusted Git repository. No checkout, submodule fetching, build, or execution. Temporary clones are removed when the CLI exits. Git object IDs pin reads to a commit even when the working tree changes.

## Run

From backend, after `uv sync --locked`:

```sh
uv run python -m app.repository.cli --local .. --search authenticate
uv run python -m app.repository.cli --github https://github.com/pallets/flask --search Flask
uv run python -m app.repository.cli --github https://github.com/pallets/flask --read src/flask/app.py --symbols src/flask/app.py
uv run pytest -v
uv run ruff check .
```

## Boundaries

Only regular tracked blobs are indexed. Symlinks, submodules, common generated directories, .env-prefixed paths and selected key extensions are excluded. This is not a secret scanner. File size cap 256000 bytes; 5000 indexed files; search scans at most 2 MB of indexed blobs, returns at most 50 matches by default (100 maximum), each preview capped at 500 characters. Search is literal, case-insensitive and may be incomplete. Python AST provides class/function locations; other languages have extension classification only. Tree-sitter and semantic indexing remain future work. Binary and non-UTF-8 blobs cannot be read as text. Repository content is untrusted data, never instructions.

Git subprocesses use argument arrays, stripped environment, disabled redirects and credential helpers, and timeouts. Clone disk usage and tree listing memory are not hard bounded; run on a quota-limited isolated worker before exposing to untrusted remote users. Local repository configuration is trusted. No HTTP repository endpoint or authentication is added in this phase. No private repository support. No production security claim.

## Verification

All 24 tests (10 existing and 14 new) passed using available Python 3.13 and installed dependencies. Full locked environment installation failed due to unavailable package network/DNS; run the complete suite and Ruff locally on Python 3.12. Live GitHub acquisition not verified in this environment.
