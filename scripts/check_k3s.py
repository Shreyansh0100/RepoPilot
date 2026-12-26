"""Read-only deployment checks. Never print pod environment or secret data."""

import argparse
import json
import re
import subprocess
import sys
from http.client import HTTPSConnection
from urllib.parse import urlsplit


def check(data, name, expected):
    spec, status = data["spec"], data.get("status", {})
    container = next(
        (c for c in spec["template"]["spec"]["containers"] if c["name"] == name), None
    )
    if not container:
        raise SystemExit("Studio container name missing")
    if container["image"] != expected:
        raise SystemExit("Unexpected Studio image reference")
    if spec.get("replicas", 1) != 1:
        raise SystemExit(
            "Review session affinity and in-memory state before scaling Studio"
        )
    if status.get("observedGeneration", 0) < data["metadata"]["generation"]:
        raise SystemExit("Pending generation")
    if any(
        status.get(field) != 1
        for field in (
            "replicas",
            "updatedReplicas",
            "availableReplicas",
            "readyReplicas",
        )
    ) or status.get("unavailableReplicas", 0):
        raise SystemExit("Deployment still changing or unavailable")
    print("One updated, ready replica. Image reference matches.")
    print("Resources", container.get("resources", {}))
    if "@sha256:" not in expected:
        print("Warning: a tag alone cannot verify image contents.")


def boundary(url):
    u = urlsplit(url)
    if (
        u.scheme != "https"
        or u.path not in ("", "/")
        or u.query
        or u.fragment
        or not re.fullmatch(r"[a-z0-9.-]+", u.netloc)
    ):
        raise SystemExit(
            "Supply a plain HTTPS origin with no credentials, path or port"
        )
    conn = HTTPSConnection(u.netloc, timeout=10)
    try:
        conn.request("GET", "/studio-api/live")
        r = conn.getresponse()
        if r.status != 401 or r.read(32) != b"Sign in":
            raise SystemExit(f"Unexpected signed-out response (HTTP {r.status})")
        if "no-store" not in r.getheader("Cache-Control", ""):
            raise SystemExit("Missing Phase 17 cache policy. Check image and ingress.")
        print(
            "TLS and signed-out boundary passed. Authenticated readiness remains manual."
        )
    finally:
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("context", "namespace", "deployment", "container", "image", "url"):
        parser.add_argument("--" + key, required=True)
    args = parser.parse_args()
    try:
        raw = subprocess.check_output(
            [
                "kubectl",
                "--context=" + args.context,
                "--namespace=" + args.namespace,
                "--request-timeout=15s",
                "get",
                "deployment/" + args.deployment,
                "-o",
                "json",
            ],
            timeout=25,
        )
        check(json.loads(raw), args.container, args.image)
        boundary(args.url)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        sys.exit("Check failed: " + type(error).__name__)
