"""Score a committed local checkout against user-owned query labels."""

import argparse
import ast
import json
import os
from pathlib import Path
from time import perf_counter

from app.rag.retriever import Retriever
from app.rag.shortlist import focus
from app.repository.index import RepositoryIndex
from app.validation.compare14 import evidence
from app.validation.compare15 import position
from app.validation.prose import MODES, gold


def run(path, labels, workspace):
    repo = RepositoryIndex(path)
    if not labels:
        raise ValueError("Expected at least one label")
    rows = []
    for q, p, s in labels:
        if p not in repo.files:
            raise ValueError(f"Target excluded from repository metadata: {p}")
        if s.startswith("::"):
            lines = [
                n.lineno for n in ast.parse(repo.read(p)).body if getattr(n, "name", None) == s[2:]
            ]
            if len(lines) != 1:
                raise ValueError(f"Ambiguous top-level label {s}")
            targets = [(p, lines[0])]
        else:
            targets = gold(repo, p, s)
        rows.append({"query": q, "target": targets})
    result = {"commit": repo.commit, "files": len(repo.files), "rows": rows, "summary": {}}
    budget = 8000000 if workspace else 2000000
    repo.prefetch(budget)
    for mode in (*MODES, "v18_focused"):
        if mode == "v18_focused":
            start = perf_counter()
            for row in rows:
                view = focus(repo, row["query"])
                view.prefetch(budget)
                idx = Retriever(
                    view, mode="v18", max_bytes=budget, max_chunks=6000 if workspace else 1500
                )
                avail = [(c.file_path, c.start_line, c.end_line) for c in idx.chunks]
                hits = evidence(idx, row["query"], not workspace)[:10]
                row[mode] = {
                    "rank": position(hits, row["target"]),
                    "indexed": bool(position(avail, row["target"])),
                    "first": hits[:1],
                }
                del idx
            result["summary"][mode] = {
                "n": len(rows),
                "unindexed": sum(not r[mode]["indexed"] for r in rows),
                "total_seconds": round(perf_counter() - start, 2),
                "hits_at_1_5_10": [
                    sum((r[mode]["rank"] or 11) <= k for r in rows) for k in (1, 5, 10)
                ],
            }
            continue
        start = perf_counter()
        idx = Retriever(
            repo,
            mode=mode,
            max_bytes=8000000 if workspace else 2000000,
            max_chunks=6000 if workspace else 1500,
        )
        built = perf_counter()
        avail = [(c.file_path, c.start_line, c.end_line) for c in idx.chunks]
        missing = 0
        for row in rows:
            hits = evidence(idx, row["query"], not workspace)[:10]
            missing += int(not position(avail, row["target"]))
            row[mode] = {
                "rank": position(hits, row["target"]),
                "indexed": bool(position(avail, row["target"])),
                "first": hits[:1],
            }
        ranks = [r[mode]["rank"] or 11 for r in rows]
        result["summary"][mode] = {
            "n": len(rows),
            "unindexed": missing,
            "partial": bool(idx.truncated or idx.skipped),
            "chunks": len(avail),
            "build_seconds": round(built - start, 2),
            "hits_at_1_5_10": [sum(r <= k for r in ranks) for k in (1, 5, 10)],
        }
        del idx
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", type=Path)
    parser.add_argument("labels", type=Path)
    parser.add_argument("--workspace", action="store_true")
    args = parser.parse_args()
    if os.getenv("REPOPILOT_LOCAL_EMBEDDER") or os.getenv("REPOPILOT_LOCAL_RERANKER"):
        parser.error("Unset local model paths for this comparison")
    print(
        json.dumps(
            run(args.repository, json.loads(args.labels.read_text()), args.workspace), indent=2
        )
    )
