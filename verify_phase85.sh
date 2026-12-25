#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
bash verify_phase8.sh
cd backend
uv run --locked python -m app.validation doctor
echo "Local verification finished. No paid calls were made."
