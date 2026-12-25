#!/usr/bin/env bash
# Run from any directory with bash. Leaves local services running for development.
set -euo pipefail
cd "$(dirname "$0")"
docker info >/dev/null
if [ -n "${RP7_DATABASE_URL:-}${RP7_REDIS_URL:-}${RP7_TOKEN:-}${RP7_CACHE_PASSWORD:-}${RP7_DB_PASSWORD:-}" ]; then
  echo "Custom RP7 variables detected. Use a clean terminal for local Docker verification."
  exit 1
fi
uv sync --locked
uv run --locked ruff check .
uv run --locked python -m app.memory.cli init
compose=(docker compose --env-file .env.phase7 -f compose.phase7.yaml)
"${compose[@]}" up -d --wait --wait-timeout 120
uv run --locked python -m app.memory.cli migrate
docker image inspect repopilot-sandbox:6 >/dev/null 2>&1 || docker build -t repopilot-sandbox:6 ./sandbox_image
REPOPILOT_STORAGE_TEST=1 REPOPILOT_DOCKER_TEST=1 uv run --locked pytest -q
uv run --locked python -m app.memory.verify
"${compose[@]}" ps
echo "Phase 7 verification passed."
