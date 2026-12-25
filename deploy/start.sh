#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
test -f .env || { echo "First run python3 deploy/setup.py from the project root"; exit 1; }
bash build.sh
docker compose --env-file .env -f compose.yaml run --rm studio python -m app.memory.cli migrate
docker compose --env-file .env -f compose.yaml up -d --wait
