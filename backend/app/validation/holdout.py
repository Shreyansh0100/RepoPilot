"""Fifty additional labeled retrieval probes. No model requests."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from app.rag.benchmark import PROJECTS
from app.rag.retriever import Retriever
from app.rag.workspace import rank
from app.repository.github import clone
from app.repository.index import RepositoryIndex
from app.validation.__main__ import save


def cases():
    for line in Path(__file__).with_suffix(".txt").read_text().splitlines():
        if "|" not in line:
            project, path = line.split()
        else:
            name, query = line.split("|", 1)
            yield project, path, name, query


def evaluate(root=None):
    rows = []
    commits = {}
    for project in sorted({r[0] for r in cases()}):
        with TemporaryDirectory() as tmp:
            repo = RepositoryIndex(
                root / project
                if root
                else clone("https://github.com/" + PROJECTS[project][0], Path(tmp))
            )
            commits[project] = repo.commit
            from app.repository.priority import priority

            repo.files = dict(sorted(repo.files.items(), key=lambda x: priority(x[0])))
            repo.prefetch(8_000_000)
            index = Retriever(repo, max_bytes=8_000_000, max_chunks=6000)
            tables = {}
            for key, path, name, query in cases():
                if key != project:
                    continue
                if path not in tables:
                    tables[path] = repo.symbols(path)
                lines = [s.line for s in tables[path] if s.name == name]
                if not lines:
                    raise SystemExit(f"Upstream drift at {project}/{path} {name}")
                evidence = rank(index, query, query, 16000)["evidence"]
                position = next(
                    (
                        i
                        for i, e in enumerate(evidence, 1)
                        if e["file_path"] == path
                        and any(e["start_line"] <= line <= e["end_line"] for line in lines)
                    ),
                    None,
                )
                rows.append(
                    {
                        "project": project,
                        "query": query,
                        "symbol": name,
                        "path": path,
                        "rank": position,
                    }
                )
    if len(rows) != 50:
        raise SystemExit("Expected 50 retrieval tasks")
    scores = {
        f"recall@{k}": sum((r["rank"] or 99) <= k for r in rows) / len(rows) for k in (1, 3, 5, 10)
    }
    print(json.dumps(scores))
    print(
        save(
            "evaluation-" + uuid4().hex + ".json",
            {"mode": "offline_retrieval", "commits": commits, "scores": scores, "rows": rows},
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path)
    evaluate(parser.parse_args().root)
