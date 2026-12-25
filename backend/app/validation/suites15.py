"""Independent labels from source text and Python syntax. No retrieval imports."""

import ast
import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from importlib.metadata import distribution
from pathlib import Path
from types import SimpleNamespace

from app.core.exceptions import ValidationError
from app.repository.github import clone
from app.repository.index import RepositoryIndex
from app.repository.priority import priority

DEV = ("packaging", "h11")
HOLDOUT = ("anyio", "pluggy", "tenacity", "urllib3", "uvicorn")
PUBLIC = {
    "attrs": "python-attrs/attrs",
    "rich": "Textualize/rich",
    "itsdangerous": "pallets/itsdangerous",
}
# Separate earlier benchmark projects even when the package and source names differ.
PRIOR = {
    "sample",
    "sampleproject",
    "click",
    "flask",
    "fastapi",
    "requests",
    "starlette",
    "httpx",
    "dotenv",
    "python-dotenv",
    "repopilot",
}
LIMIT = 8_000_000


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class Question:
    group: str
    query: str
    gold: tuple[tuple[str, int], ...]


class Package:
    """Installed pure Python files from the locked runner environment."""

    truncated = False

    def __init__(self, name):
        if name not in (*DEV, *HOLDOUT):
            raise ValueError("Unknown package")
        dist = distribution(name)
        tree = Path(dist.locate_file(name))
        self.text = {
            name + "/" + p.relative_to(tree).as_posix(): p.read_text(encoding="utf-8")
            for p in sorted(tree.rglob("*.py"))
            if p.is_file() and not p.is_symlink()
        }
        if not self.text:
            raise ValueError("Missing package sources: " + name)
        self.files = {
            p: SimpleNamespace(path=p, size=len(t.encode())) for p, t in self.text.items()
        }
        self.commit = dist.version + "+" + digest(self.text)

    def read(self, path):
        return self.text[path]


def checkout(name, root):
    """Bare public Git inputs only. Freeze to first successful fetch, never update."""
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "repository.git"
    pin = folder / "commit.txt"
    if not path.exists():
        if pin.exists():
            raise ValueError(f"Missing pinned snapshot for {name}")
        print("Fetching", PUBLIC[name], flush=True)
        path = clone("https://github.com/" + PUBLIC[name], folder.resolve())
    repo = RepositoryIndex(path)
    if pin.exists():
        if pin.read_text().strip() != repo.commit:
            raise ValueError(f"Snapshot changed for {name}")
    else:
        pin.write_text(repo.commit + "\n")
    repo.prefetch(LIMIT)
    return repo


def sample_sources(repo):
    # Label a fixed byte window without looking at search scores or retrieved chunks.
    remaining = LIMIT
    for path, entry in sorted(repo.files.items()):
        if not path.endswith(".py") or priority(path) != 0 or entry.size > remaining:
            continue
        remaining -= entry.size
        try:
            text = repo.read(path)
            yield path, text, ast.parse(text)
        except (ValidationError, ValueError, RecursionError, SyntaxError, OverflowError):
            continue


def question_set(repo, manual=(), per_group=6):
    pools = defaultdict(lambda: defaultdict(set))
    symbols = defaultdict(list)
    for path, text, tree in sample_sources(repo):
        lines = text.splitlines()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                symbols[path, node.name].append(node.lineno)
                if node.name.startswith("_") or len(node.name) < 4:
                    continue
                pools["identifier"][node.name].add((path, node.lineno))
                doc = ast.get_docstring(node, clean=True)
                if doc:
                    summary = " ".join(doc.splitlines()[0].split())
                    if 32 <= len(summary) <= 145 and node.name.lower() not in summary.lower():
                        pools["doc_excerpt"][summary].add((path, node.lineno))
            if isinstance(node, (ast.Raise, ast.Return, ast.Assert)) and len(path) < 240:
                line = node.lineno
                q = f'Investigate the crash at File "{path}", line {line}'
                pools["traceback"][q].add((path, line))
            if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call) and node.exc.args:
                arg = node.exc.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    literal = arg.value
                    if (
                        12 <= len(literal) <= 140
                        and literal.isprintable()
                        and '"' not in literal
                        and len(literal.split()) >= 3
                        and literal in lines[arg.lineno - 1]
                    ):
                        pools["diagnostic"][f'Where is this error raised? "{literal}"'].add(
                            (path, arg.lineno)
                        )
    questions = []
    for kind, queries in sorted(pools.items()):
        candidates = [q for q in queries if len(queries[q]) == 1 and len(q) <= 500]
        for q in sorted(candidates, key=lambda x: digest(["phase15", kind, x]))[:per_group]:
            questions.append(Question(kind, q, tuple(sorted(queries[q]))))
    for path, name, q in manual:
        lines = symbols[path, name]
        if len(lines) != 1:
            raise ValueError(f"Label drift at {path} {name}: {len(lines)} definitions")
        questions.append(Question("human_description", q, ((path, lines[0]),)))
    if len({q.query for q in questions}) != len(questions):
        raise ValueError("Duplicate question")
    return questions
