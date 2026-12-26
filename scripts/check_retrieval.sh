#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../backend"
export REPOPILOT_ALLOW_PAID=0 LANGCHAIN_TRACING_V2=false LANGSMITH_TRACING=false
unset GOOGLE_API_KEY GEMINI_API_KEY OPENAI_API_KEY RP10_GOOGLE_KEY REPOPILOT_LOCAL_EMBEDDER REPOPILOT_LOCAL_RERANKER
run_locked() { uv run --locked "$@"; }
case "${1:-quick}" in
  quick)
    export REPOPILOT_RETRIEVAL=v10
    run_locked pytest -q tests/test_modes.py tests/test_ranges.py tests/test_investigation20.py tests/test_phase21.py ;;
  release)
    for mode in v15 v18 v19; do
      echo "Checking $mode routing and workspace behavior"
      export REPOPILOT_RETRIEVAL="$mode"
      run_locked pytest -q tests/test_rag.py tests/test_workflow.py tests/test_modes.py
    done
    export REPOPILOT_RETRIEVAL=v10
    run_locked python -u -m app.validation.release_ranks ;;
  *) echo "Use quick or release"; exit 2 ;;
esac
