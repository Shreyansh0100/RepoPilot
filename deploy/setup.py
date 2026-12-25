"""Prepare a private environment file for the single-operator server."""

import os
import re
import secrets
from getpass import getpass
from pathlib import Path

dest = Path(__file__).parent / ".env"
values = {
    "RP10_DOMAIN": input("DNS name without https:// ").strip(),
    "RP10_GITHUB_ID": input("Allowed numeric GitHub user ID ").strip(),
    "RP10_CLIENT_ID": input("GitHub OAuth app client ID ").strip(),
    "RP10_CLIENT_SECRET": getpass("GitHub OAuth app secret (hidden) ").strip(),
}
if (
    input(
        "To enable public-code Gemini after checking your Free Tier, type FREE. Return keeps demo only. "
    )
    == "FREE"
):
    values.update(
        RP10_GOOGLE_KEY=getpass("Google key (hidden) ").strip(), RP10_GEMINI_FREE_CONFIRMED="yes"
    )
if not values["RP10_GITHUB_ID"].isdigit() or not all(
    re.fullmatch(r"[A-Za-z0-9._-]+", v) for v in values.values()
):
    raise SystemExit("Invalid field. Nothing saved.")
for k in ("DB_SECRET", "HISTORY_SECRET", "CACHE_SECRET"):
    values[k] = secrets.token_hex(32)
with os.fdopen(os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
    for k, v in values.items():
        f.write(f"{k}={v}\n")
print("Created deploy/.env. Keep it private and back it up securely.")
