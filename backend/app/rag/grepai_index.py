"""Explicit local indexing of a bounded Git snapshot, outside the checkout."""

import argparse
import hashlib
import json
import os
import re
import subprocess
from copy import copy
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

from app.core.exceptions import ValidationError
from app.rag.grepai_mcp import environment, executable
from app.repository.index import RepositoryIndex
from app.repository.priority import priority

BUDGET = 16_000_000


def directory(commit):
    if not re.fullmatch("[a-f0-9]{40}|[a-f0-9]{64}", commit):
        raise ValueError("Expected full Git commit")
    return Path.home() / ".cache" / "repopilot" / "grepai-v1" / commit


def config(root):
    path = root / ".grepai/config.yaml"
    if path.is_symlink() or (root / ".grepai").is_symlink():
        raise ValueError("Unexpected symlink")
    raw = path.read_bytes()
    data = yaml.safe_load(raw)
    emb = data["embedder"]
    if (
        emb["provider"] != "ollama"
        or emb["model"] != "nomic-embed-text"
        or emb.get("endpoint", "").rstrip("/")
        not in {"http://localhost:11434", "http://127.0.0.1:11434", ""}
        or data["store"]["backend"] != "gob"
    ):
        raise ValueError("Expected local Ollama and GOB")
    return hashlib.sha256(raw).hexdigest()


def ready(commit):
    folder = directory(commit)
    root = folder / "src"
    if (folder / "manifest.json").is_symlink():
        raise ValueError("Unexpected manifest symlink")
    if folder.is_symlink() or root.is_symlink():
        raise ValueError("Unexpected cache symlink")
    record = json.loads((folder / "manifest.json").read_text())
    if record["commit"] != commit or record["config"] != config(root):
        raise ValueError("Index mismatch")
    return root, record


def export(repo, root):
    selected = {}
    left = BUDGET
    for path in sorted(repo.files, key=lambda p: (priority(p), p)):
        entry = repo.files[path]
        if (
            priority(path) != 0
            or not entry.size
            or entry.size > left
            or len(path.encode()) > 900
            or "\\" in path
            or any(not p or p.startswith(".") for p in path.split("/"))
        ):
            continue
        selected[path] = entry
        left -= entry.size
    view = copy(repo)
    view.files = selected
    view.prefetch(BUDGET)
    files = {}
    for path, entry in selected.items():
        try:
            text = view.read(path)
        except ValidationError:
            continue
        dest = root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as f:
            f.write(text.encode())
        files[path] = entry.oid
    if not files:
        raise ValueError("No eligible production source files")
    return files


def build(repo):
    dest = directory(repo.commit)
    if dest.exists():
        return ready(repo.commit)
    dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp)
        root = stage / "src"
        root.mkdir()
        (stage / "home").mkdir()

        def run(*args):
            subprocess.run(
                [executable(), *args],
                cwd=root,
                env=environment(root),
                stdin=subprocess.DEVNULL,
                timeout=3600,
                check=True,
            )

        run(
            "init",
            "--yes",
            "--provider",
            "ollama",
            "--model",
            "nomic-embed-text",
            "--backend",
            "gob",
        )
        config(root)
        files = export(repo, root)
        print("Indexing", len(files), "source files with local Ollama", flush=True)
        run("index")
        record = {"commit": repo.commit, "files": files, "config": config(root)}
        (stage / "manifest.json").write_text(json.dumps(record))
        stage.rename(dest)
    return ready(repo.commit)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    folder, manifest = build(RepositoryIndex(args.repository))
    print("Private snapshot", folder, "files", len(manifest["files"]))
