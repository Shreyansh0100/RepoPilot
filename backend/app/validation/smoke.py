"""Verify an actual Uvicorn process and token-protected history over HTTP."""

import json
import os
import subprocess
import sys
import time
from http.client import HTTPConnection


def request(path, auth=False):
    conn = HTTPConnection("127.0.0.1", 8000, timeout=8)
    headers = {"Authorization": "Bearer " + os.environ["RP7_TOKEN"]} if auth else {}
    try:
        conn.request("GET", "/api/v1/" + path, headers=headers)
        response = conn.getresponse()
        return response.status, json.loads(response.read())
    finally:
        conn.close()


def main():
    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8000",
            "--no-access-log",
        ]
    )
    try:
        for _ in range(80):
            if server.poll() is not None:
                raise SystemExit("API failed to start")
            try:
                if request("health/ready")[0] == 200:
                    break
            except OSError:
                pass
            time.sleep(0.25)
        else:
            raise SystemExit("API readiness timeout")
        if request("history/health")[0] != 401:
            raise SystemExit("Expected authentication rejection")
        code, health = request("history/health", True)
        if code != 200 or health.get("postgres") != "ready" or health.get("redis") != "ready":
            raise SystemExit("Storage check failed")
        print("API ready. History authentication, PostgreSQL and Redis verified.")
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()


if __name__ == "__main__":
    main()
