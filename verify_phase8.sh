#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
test -s frontend/dist/index.html
cd backend
uv sync --locked
uv run --locked ruff check .
if [ -f .env.phase7 ] && docker info >/dev/null 2>&1; then
  docker compose --env-file .env.phase7 -f compose.phase7.yaml up -d --wait --wait-timeout 120
  uv run --locked python -m app.memory.cli migrate
  docker image inspect repopilot-sandbox:6 >/dev/null 2>&1 || docker build -t repopilot-sandbox:6 ./sandbox_image
  export REPOPILOT_STORAGE_TEST=1 REPOPILOT_DOCKER_TEST=1
fi
uv run --locked pytest -q
