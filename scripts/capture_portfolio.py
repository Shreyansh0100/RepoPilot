#!/usr/bin/env python3
"""Capture the actual RepoPilot scripted demo, without any model requests.

From the project root:
  uv run --no-project --with playwright --with pillow python scripts/capture_portfolio.py --docker
Omit --docker for a static preview. Requires the previously built frontend
and backend .venv. This launches a separate, loopback-only Studio process.
"""
from __future__ import annotations

import argparse
import os
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
MEDIA = ROOT / "docs/portfolio/media"
START = "<!-- PORTFOLIO_MEDIA_START -->"
END = "<!-- PORTFOLIO_MEDIA_END -->"
PNG_NAMES = ["studio-overview.png", "studio-evidence.png",
             "studio-tests.png", "studio-activity.png"]
OUTPUTS = PNG_NAMES + ["studio-demo.gif"]

SERVER = """
import os
from pathlib import Path
import uvicorn
from app.studio.server import create_studio
port = int(os.environ["RP_CAPTURE_PORT"])
key = os.environ["RP_CAPTURE_KEY"]
app = create_studio(Path.cwd().parent, key, port)
uvicorn.run(app, host="127.0.0.1", port=port, access_log=False,
            log_level="warning")
"""


def die(message: str) -> None:
    raise SystemExit(message)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for_server(proc, port: int, key: str) -> None:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/studio-api/status",
        headers={"Authorization": "Bearer " + key},
    )
    until = time.monotonic() + 45
    while time.monotonic() < until:
        if proc.poll() is not None:
            die("Local Studio failed to start. Run bash verify.sh and retry.")
        try:
            with opener.open(req, timeout=2) as answer:
                if answer.status == 200:
                    return
        except (OSError, urllib.error.URLError, urllib.error.HTTPError):
            time.sleep(0.25)
    die("Studio did not become ready. Run bash verify.sh and retry.")


def media_block(docker: bool) -> str:
    mode = ("Scripted local demonstration with real Docker regression results; "
            "not a live-model repair."
            if docker else
            "Scripted static preview; test plan only, no tests executed.")
    return (
        f"{START}\n"
        "![RepoPilot Studio: agent workflow, candidate diff and run summary]"
        "(docs/portfolio/media/studio-overview.png)\n\n"
        f"_{mode}_\n\n"
        "[Animated walkthrough (GIF)](docs/portfolio/media/studio-demo.gif) · "
        "[Source evidence](docs/portfolio/media/studio-evidence.png) · "
        "[Regression view](docs/portfolio/media/studio-tests.png) · "
        "[Agent activity](docs/portfolio/media/studio-activity.png)\n\n"
        "The GIF sequences genuine Studio captures. "
        "See the [demo guide](docs/portfolio/demo.md) to reproduce it.\n"
        f"{END}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docker", action="store_true",
                        help="Run the demo regression against original and candidate in Docker.")
    parser.add_argument("--replace", action="store_true",
                        help="Replace previously generated portfolio media.")
    args = parser.parse_args()
    py = ROOT / "backend/.venv/bin/python"
    if not (py.is_file() and (ROOT / "frontend/dist/index.html").is_file()):
        die("Backend environment or frontend build missing. Run bash verify.sh first.")
    if args.docker:
        try:
            subprocess.run(["docker", "image", "inspect", "repopilot-sandbox:6"],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.CalledProcessError):
            die("Start Docker Desktop and run bash verify.sh to build the sandbox image.")
    original = README.read_text(encoding="utf-8")
    if original.count(START) != 1 or original.count(END) != 1:
        die("Expected portfolio media markers in README. Install portfolio package first.")
    if any(p.is_symlink() for p in (MEDIA, MEDIA.parent, README, *(MEDIA / name for name in OUTPUTS))):
        die("Unexpected symlink in portfolio paths; nothing modified.")
    if any((MEDIA / name).exists() for name in OUTPUTS) and not args.replace:
        die("Media already exists. Use --replace to regenerate.")
    # Dependencies are intentionally isolated from the application's uv lock.
    from playwright.sync_api import sync_playwright, expect, Error as BrowserError
    from PIL import Image

    port, key = free_port(), secrets.token_urlsafe(32)
    env = dict(os.environ)
    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GEMINI_BASE_URL",
                 "GOOGLE_GENAI_USE_VERTEXAI", "GOOGLE_GENAI_USE_ENTERPRISE",
                 "LANGCHAIN_API_KEY", "LANGSMITH_API_KEY", "OPENAI_ADMIN_KEY",
                 "VIRTUAL_ENV", "PYTHONPATH"):
        env.pop(name, None)
    env.update(REPOPILOT_ALLOW_PAID="0", REPOPILOT_PROVIDER="openai",
               OPENAI_API_KEY="", LANGSMITH_TRACING="false", LANGCHAIN_TRACING_V2="false",
               RP7_DATABASE_URL="", RP7_REDIS_URL="", RP7_TOKEN="",
               RP_CAPTURE_PORT=str(port), RP_CAPTURE_KEY=key)
    print("Starting real local Studio. No provider inference or persistence.")
    with tempfile.TemporaryDirectory(prefix="repopilot-capture-") as temp:
        tmp = Path(temp)
        with (tmp / "server.log").open("w") as log:
            proc = subprocess.Popen([str(py), "-c", SERVER], cwd=ROOT / "backend", env=env,
                                    stdout=log, stderr=subprocess.STDOUT)
            try:
                wait_for_server(proc, port, key)
                with sync_playwright() as p:
                    try:
                        browser = p.chromium.launch(channel="chrome", headless=True)
                    except BrowserError:
                        try:
                            browser = p.chromium.launch(headless=True)
                        except BrowserError:
                            die("No browser available. Install Playwright Chromium as shown in the demo guide.")
                    try:
                        ctx = browser.new_context(viewport={"width": 1600, "height": 1000},
                                                  device_scale_factor=1, color_scheme="dark")
                        page = ctx.new_page()
                        page.set_default_timeout(120_000)
                        # The existing Studio frontend consumes the hash and removes it.
                        page.goto(f"http://127.0.0.1:{port}/studio/#key={key}")
                        expect(page.locator(".badge.proposal_ready")).to_be_visible(timeout=60000)
                        expect(page.get_by_role("button", name="Re-run", exact=True)).to_be_visible(timeout=30000)
                        page.wait_for_function("location.hash === ''")
                        if args.docker:
                            page.get_by_role("button", name="New run", exact=True).click()
                            box = page.get_by_label("Run Python tests in Docker")
                            box.check()
                            expect(box).to_be_checked()
                            with page.expect_response(lambda r: r.url.endswith("/studio-api/run")
                                                      and r.request.method == "POST", timeout=30000):
                                page.get_by_role("button", name="Start run", exact=True).click()
                            expect(page.locator(".badge.proposal_ready")).to_be_visible(timeout=240000)
                            expect(page.get_by_role("button", name="Re-run", exact=True)).to_be_visible(timeout=30000)
                        def tab(label):
                            page.get_by_role("button", name=re.compile(r"^" + label + r"(?:\s*\d+)?$")).first.click()
                        def shot(name):
                            page.evaluate("document.fonts.ready")
                            page.screenshot(path=tmp / name, animations="disabled")
                        tab("Tests")
                        if args.docker:
                            expect(page.locator(".testinfo")).to_contain_text("baseline · failed")
                            expect(page.locator(".testinfo")).to_contain_text("candidate · passed")
                        else:
                            expect(page.locator(".testinfo")).to_contain_text("Test plan only")
                        tab("Changes")
                        shot(PNG_NAMES[0])
                        tab("Evidence")
                        shot(PNG_NAMES[1])
                        tab("Tests")
                        shot(PNG_NAMES[2])
                        page.get_by_role("button", name="Show full activity").click()
                        expect(page.get_by_role("dialog")).to_be_visible()
                        shot(PNG_NAMES[3])
                        ctx.close()
                    finally:
                        browser.close()
                frames = []
                for name in PNG_NAMES:
                    with Image.open(tmp / name) as im:
                        frame = im.convert("RGB")
                        frame.thumbnail((1280, 800), Image.Resampling.LANCZOS)
                        frames.append(frame.quantize(colors=256))
                frames[0].save(tmp / OUTPUTS[-1], save_all=True,
                               append_images=frames[1:], duration=[3500, 3000, 3500, 3500],
                               loop=0, disposal=2)
                if README.read_text(encoding="utf-8") != original:
                    die("README changed while capturing; no portfolio files updated.")
                MEDIA.mkdir(parents=True, exist_ok=True)
                for name in OUTPUTS:
                    shutil.copy2(tmp / name, MEDIA / name)
                head, tail = original.split(START, 1)
                _, tail = tail.split(END, 1)
                README.write_text(head + media_block(args.docker) + tail, encoding="utf-8")
                print("Capture complete. Review the images and GIF under docs/portfolio/media/ before Git staging.")
            except BrowserError:
                die("Capture could not finish the actual Studio workflow. No screenshots were published; see the manual capture guide.")
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


if __name__ == "__main__":
    main()
