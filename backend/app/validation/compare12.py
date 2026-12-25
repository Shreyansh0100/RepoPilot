"""Measure v11 and v12 on identical commits, including Click and HTTPX probes."""

import argparse
import json
import os
import resource
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from app.rag.retriever import Retriever
from app.rag.workspace import rank
from app.repository.github import clone, git, github_url
from app.repository.index import RepositoryIndex
from app.validation.compare11 import SOURCES, summarize, tasks

PROJECTS = {**SOURCES, "click": "pallets/click", "httpx": "encode/httpx"}


def cases():
    yield from tasks()
    for filename, group in (("probes12.txt", "click12"), ("probes12_holdout.txt", "httpx12")):
        for line in Path(__file__).with_name(filename).read_text().splitlines():
            if "|" not in line:
                project, path = line.split()
            else:
                symbol, query = line.split("|", 1)
                yield project, group, path, symbol, query


def acquire(project, workspace):
    url = "https://github.com/" + PROJECTS[project]
    if project in {"click", "httpx"}:
        tag = "8.2.1" if project == "click" else "0.28.1"
        target = workspace / "repository.git"
        git(["clone", "--bare", "--depth=1", "--branch", tag, "--",
             github_url(url), str(target)], workspace, timeout=90)
        return target
    return clone(url, workspace)


def evaluate(project, path, group, queries, cache):
    repo = RepositoryIndex(path)
    repo.prefetch(8_000_000)
    rows = []
    for _, _, file, symbol, query in queries:
        lines = [s.line for s in repo.symbols(file) if s.name == symbol]
        if len(lines) != 1:
            raise SystemExit(f"Missing or ambiguous target: {project} {file} {symbol}")
        rows.append({
            "project": project, "group": group, "query": query, "file": file,
            "symbol": symbol, "line": lines[0], "commit": repo.commit,
        })
    for mode in ("v11", "v12"):
        direct = group == "benchmark24"
        print(f"{project}/{group} {mode} building index ({len(rows)} queries)", flush=True)
        start = perf_counter()
        idx = Retriever(
            repo, mode=mode, max_bytes=2_000_000 if direct else 8_000_000,
            max_chunks=1500 if direct else 6000, semantic_cache=cache,
        )
        build_ms = round(1000 * (perf_counter() - start), 2)
        print(f"Index built in {build_ms / 1000:.1f}s", flush=True)
        for number, row in enumerate(rows, 1):
            if number == 1 or number % 5 == 0 or number == len(rows):
                print(f"{project} {mode} query {number}/{len(rows)}", flush=True)
            q = row["query"]
            start = perf_counter()
            if direct:
                evidence = [(h.chunk.file_path, h.chunk.start_line, h.chunk.end_line)
                            for h in idx.search(q, 10)]
            else:
                evidence = [(e["file_path"], e["start_line"], e["end_line"])
                            for e in rank(idx, q, q, 16000)["evidence"]]
            elapsed = round(1000 * (perf_counter() - start), 3)
            pos = next((i for i, (f, a, b) in enumerate(evidence, 1)
                        if f == row["file"] and a <= row["line"] <= b), None)
            indexed = any(c.file_path == row["file"] and c.start_line <= row["line"] <= c.end_line
                          for c in idx.chunks)
            row[mode] = {
                "rank": pos, "ms": elapsed, "build_ms": build_ms, "indexed": indexed,
                "truncated": idx.truncated, "top3": evidence[:3],
                **(idx.hybrid.telemetry() if idx.hybrid else {}),
            }
        del idx
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    location = parser.add_mutually_exclusive_group()
    location.add_argument("--root", type=Path)
    location.add_argument("--snapshot-root", type=Path, help="Reuse cloned bare repositories")
    parser.add_argument("--projects", nargs="+", choices=sorted(PROJECTS), default=sorted(PROJECTS))
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--require-models", action="store_true")
    args = parser.parse_args()
    rows = []
    cache = Path("storage/validation/local-vectors.db")
    cache.parent.mkdir(parents=True, exist_ok=True)
    for project in sorted(set(args.projects)):
        with TemporaryDirectory() as tmp:
            if args.root:
                path = args.root / project
            elif args.snapshot_root:
                folder = args.snapshot_root / ("click-8.2.1" if project == "click" else project)
                folder.mkdir(parents=True, exist_ok=True)
                path = folder / "repository.git"
                if not path.exists():
                    path = acquire(project, folder.resolve())
            else:
                path = acquire(project, Path(tmp))
            subset = [r for r in cases() if r[0] == project]
            for group in sorted({r[1] for r in subset}):
                rows.extend(evaluate(project, path, group, [r for r in subset if r[1] == group], cache))
    failed = []
    for group in sorted({r["group"] for r in rows}):
        subset = [r for r in rows if r["group"] == group]
        old, new = (summarize(subset, m) for m in ("v11", "v12"))
        print(group, len(subset), "questions (hit counts)", flush=True)
        print("v11", old, "\nv12", new, flush=True)
        for metric in ("R@1", "R@3", "R@5", "R@10", "MRR10"):
            if new[metric] < old[metric]:
                failed.append([group, metric])
        for row in subset:
            if (row["v12"]["rank"] or 100) > (row["v11"]["rank"] or 100):
                print("Regression:", row["query"], row["v11"]["rank"], "->", row["v12"]["rank"])
    if args.require_models:
        expected = "dense+cross"
        if not os.getenv("REPOPILOT_LOCAL_EMBEDDER") or not os.getenv("REPOPILOT_LOCAL_RERANKER"):
            failed.append(["models", "both local model paths required"])
        if any(r["v12"].get("local_models") != expected for r in rows):
            failed.append(["models", "model load or inference failed"])
        if not any(r["v12"].get("local_dense_queries", 0) for r in rows):
            failed.append(["models", "no dense inference observed"])
        if not any(r["v12"].get("local_cross_queries", 0) for r in rows):
            failed.append(["models", "no cross-encoder inference observed"])
    if sum((r["v12"]["rank"] == 1) for r in rows) <= sum((r["v11"]["rank"] == 1) for r in rows):
        failed.append(["overall", "no top-1 improvement"])
    if args.strict and len(rows) != 110:
        failed.append(["coverage", "expected 110 queries"])
    from statistics import median

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    peak_mb = round(peak / (1048576 if sys.platform == "darwin" else 1024), 1)
    label = "neural" if args.require_models else "offline"
    dest = Path("storage/validation") / f"phase121-{label}-{uuid4().hex}.json"
    print("Process peak MiB", peak_mb, "median query ms", median(r["v12"]["ms"] for r in rows))
    dest.write_text(json.dumps({"rows": rows, "failed": failed, "peak_mib": peak_mb, "variant": label}, indent=2))
    print("Report", dest, "Gate failures", failed, flush=True)
    if (args.strict or args.require_models) and failed:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
