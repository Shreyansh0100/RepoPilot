#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export OPENAI_API_KEY="" LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false
case "${1:-}" in
  --github|"") ;;
  *) echo "Usage: bash verify_phase86.sh [--github]"; exit 2;;
esac
bash verify_phase85.sh
cd backend
if [ "${1:-}" = --github ]; then
  uv run --locked python -m app.rag.benchmark all --strict
else
  echo "GitHub benchmark omitted. Add --github for the four public projects."
fi
echo "Phase 8.6 verification passed. No live model calls."
