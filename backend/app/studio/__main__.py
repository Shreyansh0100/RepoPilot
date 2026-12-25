import argparse
import logging
import secrets
import threading
import webbrowser
from pathlib import Path

import uvicorn

from app.studio.server import DIST, create_studio


def main():
    log = logging.getLogger("repopilot.studio")
    log.handlers = [logging.StreamHandler()]
    log.propagate = False
    log.setLevel(logging.INFO)
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, default=Path.cwd().parent)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if not (DIST / "index.html").is_file():
        parser.error("Build frontend first using npm run build.")
    key = secrets.token_urlsafe(32)
    link = f"http://127.0.0.1:{args.port}/studio/#key={key}"

    class LocalServer(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets)
            if self.started:
                print("Private Studio link (do not share):", link, flush=True)
                threading.Thread(target=webbrowser.open, args=(link,), daemon=True).start()

    LocalServer(
        uvicorn.Config(
            create_studio(args.repo.resolve(), key, args.port),
            host="127.0.0.1",
            port=args.port,
            access_log=False,
            timeout_graceful_shutdown=15,
            limit_concurrency=48,
            timeout_keep_alive=5,
        )
    ).run()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
