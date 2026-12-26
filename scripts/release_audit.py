"""Offline checks of the release checkout. Findings omit the matched text."""

import json
import re
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOKEN = re.compile(
    rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9]{36,}"
    rb"|github_pat_[A-Za-z0-9_]{60,}|sk-(?:proj-)?[A-Za-z0-9_-]{40,}|AIza[\w-]{35}"
)


def audit():
    files = (
        subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
        .decode()
        .split("\0")[:-1]
    )
    findings = []
    for name in files:
        path = ROOT / name
        if (
            path.is_symlink()
            or not path.is_file()
            or (path.name.startswith(".env") and path.name != ".env.example")
            or path.suffix
            in {".pem", ".key", ".p12", ".zip", ".bak", ".pyc", ".sqlite"}
            or set(Path(name).parts)
            & {"node_modules", ".venv", "__pycache__", ".repopilot-backups"}
        ):
            findings.append(f"Check tracked file {name}")
        elif TOKEN.search(path.read_bytes()):
            findings.append(f"Possible credential in {name}")
    for link in re.findall(r"\]\(([^)]+)\)", (ROOT / "README.md").read_text()):
        target = link.split("#")[0]
        if target and "://" not in target and target not in files:
            findings.append(f"Missing tracked link {target}")
    packages = tomllib.loads((ROOT / "backend/uv.lock").read_text())["package"]
    for package in packages:
        if "registry" in package["source"]:
            artifacts = package.get("wheels", []) + [package.get("sdist", {})]
            if not any(artifacts) or any(
                item and not re.fullmatch(r"sha256:[a-f0-9]{64}", item.get("hash", ""))
                for item in artifacts
            ):
                findings.append("Review Python hashes for " + package["name"])
    nodes = json.loads((ROOT / "frontend/package-lock.json").read_text())["packages"]
    for name, item in nodes.items():
        if name and not item.get("integrity", "").startswith(("sha512-", "sha256-")):
            findings.append("Review npm integrity for " + name)
    print(
        f"Checked {len(files)} tracked files, {len(packages)} Python and {len(nodes) - 1} npm entries"
    )
    if findings:
        raise SystemExit("\n".join(findings))


if __name__ == "__main__":
    audit()
