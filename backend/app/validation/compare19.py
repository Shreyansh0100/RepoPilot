"""Run paired offline and local MCP queries against one immutable Git snapshot."""

import argparse
import json
import os
import statistics
from pathlib import Path
from time import monotonic

from app.rag.retriever import Retriever
from app.rag.shortlist import focus
from app.rag.workspace import gather
from app.repository.index import RepositoryIndex
from app.validation.compare15 import position
from app.validation.prose import gold


def trial(repo, question, targets, mode, workspace):
    start = monotonic()
    if workspace:
        # Isolate each comparison in this single-threaded CLI.
        old = os.environ.get("REPOPILOT_RETRIEVAL")
        try:
            os.environ["REPOPILOT_RETRIEVAL"] = mode
            result = gather(repo, {"issue": question, "plan": {"query": question}}, 16000)
        finally:
            if old is None:
                os.environ.pop("REPOPILOT_RETRIEVAL", None)
            else:
                os.environ["REPOPILOT_RETRIEVAL"] = old
        hits = [(x["file_path"], x["start_line"], x["end_line"]) for x in result["evidence"]]
        status = result["retrieval"].get("grepai", {})
        partial = result["partial_index"]
    else:
        view = focus(repo, question)
        view.prefetch(2_000_000)
        idx = Retriever(view, mode=mode)
        hits = [
            (h.chunk.file_path, h.chunk.start_line, h.chunk.end_line)
            for h in idx.search(question, 10)
        ]
        status = idx.mcp
        partial = idx.truncated or bool(idx.skipped)
    return {
        "rank": position(hits, targets),
        "ms": round(1000 * (monotonic() - start)),
        "partial": partial,
        "grepai": status,
        "evidence": hits,
    }


def run(repo, labels, dest):
    if not labels:
        raise ValueError("Empty labels")
    rows = []
    failures = []
    doc = {"commit": repo.commit, "rows": rows, "summary": {}, "failures": failures}
    dest.parent.mkdir(parents=True, exist_ok=True)
    for i, (q, path, symbol) in enumerate(labels, 1):
        targets = gold(repo, path, symbol)
        print(i, "/", len(labels), q, flush=True)
        row = {"question": q, "targets": targets}
        rows.append(row)
        for route in ["direct", "workspace"]:
            data = {}
            row[route] = data
            for mode in ["v18", "v19"]:
                data[mode] = trial(repo, q, targets, mode, route == "workspace")
            mcp = data["v19"]["grepai"]
            semantic = position(mcp.get("semantic_locations", []), targets)
            data["v19"]["semantic_chunk_rank"] = semantic
            print(
                route,
                data["v18"]["rank"],
                "->",
                data["v19"]["rank"],
                "MCP mapped rank",
                semantic,
                {k: v for k, v in mcp.items() if k != "semantic_locations"},
                flush=True,
            )
            if mcp.get("status") != "used":
                failures.append([i, route, "MCP evidence missing"])
            dest.write_text(json.dumps(doc, indent=2))
    for route in ["direct", "workspace"]:
        result = {}
        doc["summary"][route] = result
        for mode in ["v18", "v19"]:
            records = [r[route][mode] for r in rows]
            ranks = [x["rank"] or 11 for x in records]
            result[mode] = {
                "hits_1_5_10": [sum(r <= k for r in ranks) for k in (1, 5, 10)],
                "mrr10": round(sum(1 / r for r in ranks if r <= 10) / len(rows), 4),
                "median_ms": statistics.median(x["ms"] for x in records),
            }
        if result["v19"]["hits_1_5_10"][1] < result["v18"]["hits_1_5_10"][1]:
            failures.append([route, "fewer top-five hits"])
        if result["v19"]["hits_1_5_10"][2] < result["v18"]["hits_1_5_10"][2]:
            failures.append([route, "fewer top-ten hits"])
    print(json.dumps(doc["summary"], indent=2))
    print("Report", dest, "Failures", failures)
    dest.write_text(json.dumps(doc, indent=2))
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", type=Path)
    parser.add_argument("--labels", type=Path, default=Path(__file__).with_name("fastapi19.json"))
    parser.add_argument("--out", type=Path, default=Path("storage/validation/phase19.json"))
    args = parser.parse_args()
    if os.getenv("REPOPILOT_LOCAL_EMBEDDER") or os.getenv("REPOPILOT_LOCAL_RERANKER"):
        parser.error("Unset optional neural models for paired comparison")
    report = run(RepositoryIndex(args.repository), json.loads(args.labels.read_text()), args.out)
    if report["failures"]:
        raise SystemExit(1)
