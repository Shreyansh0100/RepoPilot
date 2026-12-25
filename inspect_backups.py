"""Read-only inventory. Never rename, move or delete a project or backup."""

from pathlib import Path
from datetime import datetime
import subprocess

home = Path.home() / "Documents"
print("Keep your active project:", home / "Repo_Pilot")
for p in sorted(
    home.glob("repopilot-before-phase*-*"), key=lambda item: item.lstat().st_mtime, reverse=True
):
    if p.is_symlink() or not p.is_dir():
        continue
    size = subprocess.run(["du", "-sh", str(p)], capture_output=True, text=True, check=False)
    print(
        datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
        size.stdout.strip() or p,
    )
print("Inventory only. These may contain unique files. No files removed.")
