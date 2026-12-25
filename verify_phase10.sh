#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
case "${1:-}" in
  --live-studio|--studio|"") ;;
  *) echo "Usage: bash verify_phase10.sh [--studio|--live-studio]"; exit 2 ;;
esac
bash verify_phase91.sh
echo "Phase 10 · Checking deployment settings with dummy credentials"
(
  export RP10_DOMAIN=example.invalid RP10_CLIENT_ID=fixture RP10_CLIENT_SECRET=fixture RP10_GITHUB_ID=1
  export DB_SECRET=fixture CACHE_SECRET=fixture HISTORY_SECRET=fixture
  empty="$(mktemp)"
  trap 'rm -f "$empty"' EXIT
  docker compose --env-file "$empty" -f deploy/compose.yaml config --quiet
)
echo "Phase 10 · Running 50 additional public retrieval probes without model requests"
(cd backend && uv run --locked python -m app.validation.holdout)
echo "Phase 10 local gates passed. Hosted rollout and live model evaluation are separate."
case "${1:-}" in
  --studio) exec bash start_gemini.sh --only studio ;;
  --live-studio) exec bash start_gemini.sh --hybrid --studio ;;
esac
