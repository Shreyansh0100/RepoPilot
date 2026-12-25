#!/usr/bin/env bash
# Local launcher for RepoPilot Studio. Extra arguments are passed to the Python entry point.
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -f frontend/dist/index.html ]; then
  echo "Building the frontend from source..."
  (cd frontend && npm ci && npm run build)
fi
cd backend
uv sync --locked
if [ -f .env.phase7 ] && docker info >/dev/null 2>&1; then
  docker compose --env-file .env.phase7 -f compose.phase7.yaml up -d --wait --wait-timeout 120
  uv run --locked python -m app.memory.cli migrate
else
  echo "Starting Studio without starting Docker services. Static demo mode is available."
fi
exec uv run --locked python -m app.studio "$@"
