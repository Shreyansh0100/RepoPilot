"""Paired lexical retrieval diagnostics against the same immutable input."""
import argparse
import json
import statistics
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from app.rag.benchmark import DESCRIPTIVE, PROJECTS
from app.rag.retriever import Retriever
from app.rag.workspace import rank
from app.repository.github import clone
from app.repository.index import RepositoryIndex

SOURCES = {key: value[0] for key, value in PROJECTS.items()}
SOURCES["starlette"] = "Kludex/starlette"


def tasks():
    for filename, group in (("holdout.txt", "diagnostic50"), ("probes11.txt", "starlette12")):
        for line in Path(__file__).with_name(filename).read_text().splitlines():
            if "|" not in line:
                project, path = line.split()
            else:
                name, query = line.split("|", 1)
                yield project, group, path, name, query
    for project, (_, path, queries) in PROJECTS.items():
        for query, name in queries + DESCRIPTIVE.get(project, []):
            yield project, "benchmark24", path, name, query


def summarize(rows, mode):
    ranks = [r[mode]["rank"] or 100 for r in rows]
    return {
        **{f"R@{k}": sum(i <= k for i in ranks) for k in (1, 3, 5, 10)},
        "MRR10": round(sum(1 / i for i in ranks if i <= 10) / len(rows), 4),
        "median_ms": round(statistics.median(r[mode]["ms"] for r in rows), 2),
    }


def evaluate(project, path, group, cases):
    repo = RepositoryIndex(path)
    repo.prefetch(8_000_000)
    rows = []
    for _, _, file, symbol, query in cases:
        lines = [s.line for s in repo.symbols(file) if s.name == symbol]
        if len(lines) != 1:
            raise SystemExit(f"Missing or ambiguous target: {project} {file} {symbol}")
        rows.append({"project": project, "group": group, "query": query, "file": file,
                         "symbol": symbol, "line": lines[0], "commit": repo.commit})
    for mode in ("v10", "v11"):
        direct = group == "benchmark24"
        start = perf_counter()
        idx = Retriever(repo, enhanced=mode == "v11", max_bytes=2_000_000 if direct else 8_000_000,
                        max_chunks=1500 if direct else 6000)
        build_ms = round(1000 * (perf_counter() - start), 2)
        for row in rows:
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
            row[mode] = {"rank": pos, "ms": elapsed, "build_ms": build_ms, "indexed": indexed,
                             "truncated": idx.truncated, "top3": evidence[:3]}
        del idx
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="Directory of local Git repositories")
    parser.add_argument("--projects", nargs="+", choices=sorted(SOURCES), default=sorted(SOURCES))
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    rows = []
    for project in sorted(set(args.projects)):
        with TemporaryDirectory() as tmp:
            path = args.root / project if args.root else clone(
                "https://github.com/" + SOURCES[project], Path(tmp))
            subset = [r for r in tasks() if r[0] == project]
            for group in sorted({r[1] for r in subset}):
                rows.extend(evaluate(project, path, group, [r for r in subset if r[1] == group]))
    failed = []
    for group in sorted({r["group"] for r in rows}):
        subset = [r for r in rows if r["group"] == group]
        old, new = (summarize(subset, m) for m in ("v10", "v11"))
        print(group, len(subset), "questions (hit counts)", flush=True)
        print("v10", old, "\nv11", new)
        for metric in ("R@1", "R@3", "R@5", "R@10", "MRR10"):
            if new[metric] < old[metric]:
                failed.append((group, metric))
        for row in subset:
            if (row["v11"]["rank"] or 100) > (row["v10"]["rank"] or 100):
                print("Regression:", row["query"], row["v10"]["rank"], "->", row["v11"]["rank"])
        if group == "diagnostic50" and new["R@1"] <= old["R@1"]:
            failed.append((group, "no top-1 improvement"))
    dest = Path("storage/validation") / f"paired-{uuid4().hex}.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps({"rows": rows, "failed": failed}, indent=2))
    print("Report", dest, "Gate failures", failed)
    if args.strict and (failed or len(rows) != 86):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
