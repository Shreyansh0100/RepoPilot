#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export RP17_IMAGE="repopilot-studio:check-$(git write-tree)-$$"
container=""
cleanup() {
  if [[ -n "$container" ]]; then docker rm -fv "$container" >/dev/null || true; fi
}
trap cleanup EXIT
bash deploy/build.sh
container="$(docker run -d --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
  --pids-limit 128 --memory 2g --cpus 1 --tmpfs /tmp:rw,nosuid,noexec,nodev,mode=1777,size=128m \
  --tmpfs /srv/storage:rw,uid=65534,gid=65534,mode=700,size=64m \
  -e RP10_DOMAIN=pilot.example.com -e RP10_CLIENT_ID=fixture -e RP10_CLIENT_SECRET=fixture \
  -e RP10_GITHUB_ID=123 -e REPOPILOT_ALLOW_PAID=0 "$RP17_IMAGE")"
for pass in first restart; do
  if [[ "$pass" == restart ]]; then docker restart "$container" >/dev/null; fi
  docker exec -i "$container" python - <<'PY'
import http.client, json, os, time
from pathlib import Path
assert os.getuid() == 65534 and Path("/frontend/dist/index.html").is_file()
assert json.loads(Path("/srv/app/validation/descriptions15.json").read_text())
for attempt in range(60):
    conn = http.client.HTTPConnection("127.0.0.1",8000,timeout=2)
    try:
        conn.request("GET","/studio-api/live",headers={"Host":"pilot.example.com"})
        r = conn.getresponse()
        assert r.status == 401 and r.getheader("Cache-Control") == "no-store", r.status
        assert r.read() == b"Sign in"
        page=http.client.HTTPConnection("127.0.0.1",8000,timeout=3)
        page.request("GET","/showcase",headers={"Host":"pilot.example.com"})
        resp=page.getresponse()
        assert resp.status==200 and b"PYTHON" in resp.read() and resp.getheader("Content-Security-Policy")
        page.close()
        break
    except OSError:
        time.sleep(1)
    finally:
        conn.close()
else:
    raise SystemExit("Studio failed to start")
PY
  docker stats --no-stream --format 'Idle memory {{.MemUsage}} CPU {{.CPUPerc}}' "$container"
done
docker image inspect --format '{{.Id}} {{.Architecture}}' "$RP17_IMAGE"
echo "Local smoke passed. Retained $RP17_IMAGE"
