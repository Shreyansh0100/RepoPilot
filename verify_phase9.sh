#!/usr/bin/env bash
# One strict release check. This process never opts into paid inference.
set -euo pipefail
cd "$(dirname "$0")"
export REPOPILOT_ALLOW_PAID=0 OPENAI_API_KEY="" LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false
unset LANGCHAIN_API_KEY LANGSMITH_API_KEY OPENAI_ADMIN_KEY
case "${1:-}" in
  --github|"") ;;
  *) echo "Usage: bash verify_phase9.sh [--github]"; exit 2 ;;
esac
for tool in docker git python3 uv node npm; do
  command -v "$tool" >/dev/null || { echo "Missing $tool"; exit 1; }
done
docker info >/dev/null 2>&1 || { echo "Start Docker Desktop and retry."; exit 1; }
docker compose version
node -e 'const [a,b]=process.versions.node.split(".").map(Number); if(a<22 || a===22 && b<12) throw Error("Use Node 22.12 or later")'
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
echo "1/6  Studio TypeScript and production build"
mkdir "$scratch/frontend"
cp -R frontend/{index.html,package.json,package-lock.json,src,public,tsconfig.json,vite.config.ts} "$scratch/frontend/"
(cd "$scratch/frontend" && npm ci --no-fund --no-audit && npm test && npm run build)
test -s "$scratch/frontend/dist/index.html"
if [ ! -e frontend/dist ]; then cp -R "$scratch/frontend/dist" frontend/dist; fi
test -s frontend/dist/index.html
echo "2/6  Locked Python dependencies and lint"
cd backend
uv sync --locked
uv run --locked ruff check .
uv run --locked python -m app.memory.cli init
db=(docker compose --env-file .env.phase7 -f compose.phase7.yaml)
stack=(docker compose --env-file .env.phase7 -f compose.phase7.yaml -f compose.phase9.yaml)
"${stack[@]}" config --quiet
echo "3/6  Storage, migrations and test sandbox"
"${db[@]}" up -d --wait --wait-timeout 180
uv run --locked python -m app.memory.cli migrate
docker build -t repopilot-sandbox:6 ./sandbox_image
export REPOPILOT_STORAGE_TEST=1 REPOPILOT_DOCKER_TEST=1
uv run --locked python -m app.validation doctor
echo "4/6  Tests, local SDK simulation and saved repair replay"
uv run --locked pytest -q -rs --junitxml="$scratch/results.xml"
python3 - "$scratch/results.xml" <<'PY'
import sys, xml.etree.ElementTree as ET
cases=ET.parse(sys.argv[1]).findall(".//testcase")
if not cases or any(t.find("skipped") is not None for t in cases):
    raise SystemExit("Missing or skipped tests. Verification incomplete.")
print(f"{len(cases)} tests passed without skips.")
PY
uv run --locked python -m app.memory.verify
echo "5/6  Build and smoke-test the containerized read-only history API"
bash build_api9.sh
"${stack[@]}" run --rm -T --no-deps api9 python -m app.validation.smoke
if [ "${1:-}" = "--github" ]; then
  echo "6/6  Live public GitHub retrieval and scripted PyPA Docker replay"
  uv run --locked python -m app.rag.benchmark all --strict
  uv run --locked python -m app.validation.replay
else
  echo "6/6  Offline retrieval fixtures passed with pytest. Public GitHub checks omitted."
fi
echo "Phase 9 verification passed. Paid inference disabled."
