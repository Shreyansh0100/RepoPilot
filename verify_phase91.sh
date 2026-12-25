#!/usr/bin/env bash
# Run all local, Docker and GitHub gates before accepting any Google credentials.
set -euo pipefail
cd "$(dirname "$0")"
unset GOOGLE_API_KEY GOOGLE_GEMINI_BASE_URL GOOGLE_GENAI_USE_VERTEXAI GOOGLE_GENAI_USE_ENTERPRISE GEMINI_API_KEY LANGCHAIN_API_KEY LANGSMITH_API_KEY OPENAI_ADMIN_KEY
export REPOPILOT_PROVIDER=openai REPOPILOT_ALLOW_PAID=0 OPENAI_API_KEY="" LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false
case "${1:-}" in
  --live|--live-studio|"") ;;
  *) echo "Usage: bash verify_phase91.sh [--live|--live-studio]"; exit 2 ;;
esac
bash verify_phase9.sh --github
echo "Phase 9.1 automated tests passed. Live Gemini evaluation is separate."
case "${1:-}" in
  --live) exec bash start_gemini.sh ;;
  --live-studio) exec bash start_gemini.sh --studio ;;
esac
