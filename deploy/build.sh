#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
(cd frontend && npm ci --no-audit && npm run build)
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
cp deploy/Dockerfile "$tmp/"
cp -R frontend/dist "$tmp/"
cd backend
uv export --locked --no-dev --no-emit-project --format requirements-txt --output-file "$tmp/requirements.txt" >/dev/null
python3 - "$tmp" <<'PY'
import shutil,sys
from pathlib import Path
for f in Path("app").rglob("*"):
    if (f.suffix in {".py",".sql",".txt"} or f == Path("app/validation/descriptions15.json")) and f.is_file() and f.resolve()==f.absolute():
        dest=Path(sys.argv[1])/f
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(f,dest)
PY
docker build -t "${RP17_IMAGE:-repopilot-studio:10}" "$tmp"
