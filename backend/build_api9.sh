#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
ctx="$(mktemp -d)"
trap 'rm -rf "$ctx"' EXIT
uv export --locked --no-dev --no-emit-project --format requirements-txt --output-file "$ctx/requirements.txt" >/dev/null
cp Dockerfile.phase9 "$ctx/Dockerfile"
# Narrow build context. No environment files, caches, Git data or Studio key.
python3 - "$ctx" <<'PY'
from pathlib import Path
import shutil, sys
root=Path(sys.argv[1])
for path in Path("app").rglob("*"):
    if path.is_file() and path.suffix in {".py",".sql"} and path.resolve()==path.absolute():
        (root/path).parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(path,root/path)
PY
docker build -t repopilot-api:9 "$ctx"
