# Phase 7 — Run history and agent memory

## Install on your Mac

Keep Docker Desktop running. From the extracted archive, run the merge commands. For an independent checkout, skip the merge and enter its backend folder directly.

```sh
python3 merge_phase7.py ~/Documents/Repo_Pilot --dry-run
python3 merge_phase7.py ~/Documents/Repo_Pilot
cd ~/Documents/Repo_Pilot/backend
bash verify_phase7.sh
```

The installer checks every destination before writing. A conflict leaves the checkout untouched. It saves the old versions of changed files beside your project. The printed backup folder contains changes.txt. To undo the code merge, restore the originals from that folder and remove only the listed additions after checking for later edits. The backup does not contain your database. Run uv sync --locked after reverting.

The script installs locked dependencies, checks Ruff, generates backend/.env.phase7 with private credentials if absent, starts PostgreSQL and Redis on local ports 55432 and 56379, migrates PostgreSQL, and checks the Phase 6 sandbox image. It runs both integration suites, then runs two scripted sandbox workflows in separate processes. The second must recall a tested file and produce a history cache hit. No OpenAI key is required. On a new installation, expect 86 passing tests, recalled at least 1, cache hit, baseline failed and candidate passed. The initial Docker image downloads require internet. Rerunning the script creates two more demo records. It reuses existing credentials and data.

## Follow a run

1. app/graph/cli.py opts in with --persist. Without it the graph needs no database. app/graph/workflow.py hashes the repository identity through the CLI helper, recalls hints and records a UUID before invoking LangGraph. It writes an ordered event after each worker. Each write uses a short transaction in a worker thread. app/graph/state.py carries the ID and memory.
2. app/memory/001.sql defines the runs, events and lessons tables in schema rp7. The migration runner uses a transaction, advisory lock and checksums. Add a new numbered SQL file for future changes. Never edit an applied migration.
3. app/memory/store.py finalizes the run and its memory in one transaction. A lesson needs reviewer approval, a failing baseline, a passing candidate, and any discovered suite must pass. Only edited file paths, hashed issue terms and metadata become hints. A preview or failure still appears in history. A lesson describes a tested proposal. It does not establish that the user merged it.
4. The planner and solution agent receive up to three hints with related issue terms from the same repository over the last 30 days. Each contains a previous commit, attempt count and paths still present in the current index. Paths are clues and must be checked against the pinned code. demo, local absolute paths and GitHub URLs use different scopes. Moving a checkout changes its scope. Reusing a path for another project can reuse that scope. No cross-machine identity, semantic memory search or mid-run resume is assumed.
5. Redis caches event lists by run ID and revision for 120 seconds. PostgreSQL remains authoritative. Every detail request checks the run exists first. A new event changes the cache key. Losing Redis falls back to PostgreSQL. History mode requires PostgreSQL and fails explicitly when unavailable. Hard interruptions can leave a running row.
6. app/memory/config.py reads the separate credential file. app/memory/cli.py manages history. app/memory/verify.py checks process-to-process memory, the timeline and cache. tests/test_memory.py includes real concurrent writes, inaccessible Redis, deletion, scope isolation, auth and interrupted run tests. The tests create unique test scopes and remove their own database rows.

## Everyday commands

From backend, inspect a demo or run the graph on your own reviewed project.

```sh
uv run python -m app.memory.cli health
uv run python -m app.graph.cli --demo --sandbox --persist
uv run python -m app.memory.cli list --limit 5
uv run python -m app.memory.cli latest
uv run python -m app.memory.cli show RUN_UUID
```

For a paid live model run, set your Phase 2 key in .env. Use a small compatible committed Python project. The Phase 6 dependency limits still apply.

```sh
uv run python -m app.graph.cli --local /path/to/project --live --sandbox --persist "Describe the bug"
```

Live providers may receive the issue, code, recalled paths and failure excerpts. Local workflow output includes the full proposal. Keep it private. Database records omit raw prompts, patches, source, test logs and model replies. File names, commit IDs, hashed terms and timestamps can still be sensitive. Hashing is not encryption. Store .env.phase7 privately, preserve it when upgrading and never commit or paste its contents. The project ignore rules cover it. This is a local single-owner stack.

## History API for Phase 8

Start the backend with uv run uvicorn app.main:app --reload. The read-only routes in app/api/v1/endpoints/history.py require the RP7_TOKEN bearer token. This example uses the token without printing it.

```sh
uv run python - <<'PY'
import httpx
from app.memory.config import MemoryConfig
token = MemoryConfig().token.get_secret_value()
with httpx.Client(base_url="http://127.0.0.1:8000/api/v1/history/", headers={"Authorization": "Bearer " + token}) as client:
    print(client.get("health").raise_for_status().json())
    runs = client.get("runs?limit=5&offset=0").raise_for_status().json()
    if runs:
        print(client.get("runs/" + runs[0]["id"]).raise_for_status().json())
PY
```

Missing or short server tokens disable history. Keep this backend on localhost. It does not offer multi-user accounts or permissions.

## Lifecycle and recovery

```sh
docker compose --env-file .env.phase7 -f compose.phase7.yaml stop
docker compose --env-file .env.phase7 -f compose.phase7.yaml up -d --wait
uv run python -m app.memory.cli migrate
```

PostgreSQL uses a named volume. Stopping containers preserves data. Avoid removing the volume or regenerating credentials while reusing the volume. For a private backup, run the following from backend.

```sh
(umask 077; docker compose --env-file .env.phase7 -f compose.phase7.yaml exec -T postgres pg_dump -U repopilot -Fc repopilot > "$HOME/repopilot-$(date +%Y%m%d-%H%M%S).dump")
```

History remains until you explicitly delete it. The CLI supports delete RUN_UUID --confirm for a finished run, prune --days 30 --confirm for old finished runs, and recover --confirm for running jobs idle over an hour. Review the list before these operations. Deletion cascades to events and lessons. Unreachable cache entries expire within 120 seconds. Recovery marks interrupted jobs and does not restart paid calls.

If ports conflict, change the matching host port in compose.phase7.yaml and URL in .env.phase7 together. For a missing sandbox image, run docker build -t repopilot-sandbox:6 ./sandbox_image. If custom RP7 variables are exported, use a clean terminal for the local setup. External services can be configured separately with RP7_DATABASE_URL, RP7_REDIS_URL and RP7_TOKEN. Run the migrate command before --persist.
