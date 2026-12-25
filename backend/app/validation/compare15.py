"""Compare offline v14 and v15 without sending labels to either index."""

import argparse
import json
import math
import os
import resource
import statistics
import sys
from dataclasses import asdict
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from app.rag.retriever import Retriever
from app.validation.compare14 import PROBES, Corpus, evidence, preserve
from app.validation.suites15 import (
    DEV,
    HOLDOUT,
    PRIOR,
    PUBLIC,
    Package,
    checkout,
    digest,
    question_set,
)

MODES = ("v14", "v15")
ROUTES = ("direct", "workspace")


def freeze():
    app = Path(__file__).resolve().parents[1]
    return digest(
        {
            p.relative_to(app).as_posix(): p.read_text()
            for folder in ("rag", "repository", "agents")
            for p in sorted((app / folder).glob("*.py"))
        }
    )


def position(hits, gold):
    return next(
        (
            i
            for i, (p, a, b) in enumerate(hits, 1)
            if any(f == p and a <= line <= b for f, line in gold)
        ),
        None,
    )


def metrics(rows, mode):
    if not rows:
        raise ValueError("Empty evaluation")
    ranks = [r[mode]["rank"] or 11 for r in rows]
    ms = sorted(r[mode]["ms"] for r in rows)
    return {
        "n": len(rows),
        **{f"hit{k}": sum(x <= k for x in ranks) for k in (1, 3, 5, 10)},
        "mrr10": round(statistics.mean(1 / i if i <= 10 else 0 for i in ranks), 5),
        "unindexed": sum(not r[mode]["indexed"] for r in rows),
        "median_ms": round(statistics.median(ms), 3),
        "p95_ms": ms[math.ceil(0.95 * len(ms)) - 1],
    }


def paired(rows):
    diff = [(r["v14"]["rank"] or 11) - (r["v15"]["rank"] or 11) for r in rows]
    return {
        **{m: metrics(rows, m) for m in MODES},
        "wins": sum(x > 0 for x in diff),
        "ties": diff.count(0),
        "losses": sum(x < 0 for x in diff),
    }


def run_pair(repo, name, questions, direct):
    rows = [{"project": name, **asdict(q)} for q in questions]
    builds = {}
    for mode in MODES:
        start = perf_counter()
        idx = Retriever(
            repo,
            mode=mode,
            max_bytes=2_000_000 if direct else 8_000_000,
            max_chunks=1500 if direct else 6000,
        )
        builds[mode] = {
            "ms": round((perf_counter() - start) * 1000, 2),
            "partial": bool(idx.truncated or idx.skipped),
            "chunks": len(idx.chunks),
        }
        if idx.mode != mode or idx.hybrid.backend is not None:
            raise ValueError("Expected an offline ranker")
        available = [(c.file_path, c.start_line, c.end_line) for c in idx.chunks]
        for row in rows:
            start = perf_counter()
            hits = evidence(idx, row["query"], direct)
            elapsed = round(1000 * (perf_counter() - start), 3)
            row[mode] = {
                "rank": position(hits, row["gold"]),
                "hits": hits,
                "ms": elapsed,
                "indexed": bool(position(available, row["gold"])),
            }
        del idx
    return {"build": builds, "summary": paired(rows), "rows": rows}


def validate(rows):
    failed = []
    if not rows:
        return ["no rows"]
    for r in rows:
        if (
            r["group"] not in ("diagnostic", "traceback", "doc_excerpt")
            and r["v14"]["hits"] != r["v15"]["hits"]
        ):
            failed.append(["control changed", r["project"], r["query"]])
        if (r["v15"]["rank"] or 11) > (r["v14"]["rank"] or 11):
            failed.append(["regression", r["project"], r["query"]])
    if not any(
        r["group"] == "traceback" and r["v15"]["rank"] == 1 and r["v14"]["rank"] != 1 for r in rows
    ):
        failed.append("no new first-place traceback hit")
    return failed


def legacy(root):
    failed = []
    rows = preserve(root, failed, MODES)
    graphs = []
    for name, questions in PROBES.items():
        repo = Corpus(name)
        for route in ROUTES:
            by_mode = {}
            for mode in MODES:
                index = Retriever(repo, mode=mode, max_bytes=8000000, max_chunks=6000)
                by_mode[mode] = [evidence(index, q, route == "direct") for q, _ in questions]
                del index
            if by_mode["v14"] != by_mode["v15"]:
                failed.append([name, route, "graph evidence mismatch"])
            graphs.append({"name": name, "route": route, **by_mode})
    if len(rows) != 110 or sum(len(g["v15"]) for g in graphs) != 44:
        failed.append("legacy coverage")
    print(
        "Legacy graph comparisons",
        sum(len(g["v15"]) for g in graphs),
        "failures",
        failed,
        flush=True,
    )
    return {"old": rows, "graph": graphs, "failed": failed}


def evaluate(split, root):
    if (
        set(DEV) & set(HOLDOUT)
        or (set(DEV) | set(HOLDOUT)) & set(PUBLIC)
        or PRIOR & (set(DEV) | set(HOLDOUT) | set(PUBLIC))
    ):
        raise ValueError("Overlapping projects")
    names = {"dev": DEV, "holdout": HOLDOUT, "public": tuple(PUBLIC)}[split]
    labels = {}
    if split == "holdout":
        labels = json.loads(Path(__file__).with_name("descriptions15.json").read_text())
        if set(labels) != set(HOLDOUT) or any(len(v) != 4 for v in labels.values()):
            raise ValueError("Incomplete manual set")
    report = {"split": split, "failed": [], "ranker": freeze(), "projects": {}}
    fingerprints = set()
    for name in names:
        repo = checkout(name, root) if split == "public" else Package(name)
        questions = question_set(repo, labels.get(name, ()))
        fingerprint = digest([asdict(q) for q in questions])
        if (
            fingerprint in fingerprints
            or len(questions) < 10
            or not any(q.group == "traceback" for q in questions)
        ):
            raise ValueError(f"Insufficient or duplicate set for {name}")
        fingerprints.add(fingerprint)
        print(split, name, repo.commit, len(questions), "questions", flush=True)
        result = {"snapshot": repo.commit, "questions_hash": fingerprint}
        for route in ROUTES:
            result[route] = run_pair(repo, name, questions, route == "direct")
            print(route, result[route]["summary"], flush=True)
        report["projects"][name] = result
    for route in ROUTES:
        rows = [r for p in report["projects"].values() for r in p[route]["rows"]]
        report["failed"].extend([route, f] for f in validate(rows))
        report[route] = {
            k: paired([r for r in rows if r["group"] == k])
            for k in sorted({r["group"] for r in rows})
        }
        if not {"identifier", "traceback", "diagnostic", "doc_excerpt"} <= report[route].keys():
            report["failed"].append([route, "missing query group"])
        for k, stats in report[route].items():
            print(
                route,
                k,
                "n",
                stats["v14"]["n"],
                "top1",
                stats["v14"]["hit1"],
                "->",
                stats["v15"]["hit1"],
                "losses",
                stats["losses"],
                flush=True,
            )
    if freeze() != report["ranker"]:
        report["failed"].append("ranker changed mid-run")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=["dev", "holdout", "public", "legacy"])
    parser.add_argument(
        "--snapshot-root", type=Path, default=Path("storage/validation/phase15-snapshots")
    )
    args = parser.parse_args()
    if any(os.getenv(k) for k in ("REPOPILOT_LOCAL_EMBEDDER", "REPOPILOT_LOCAL_RERANKER")):
        raise SystemExit("Unset local neural model paths to compare offline modes.")
    report = (
        legacy(args.snapshot_root)
        if args.split == "legacy"
        else evaluate(args.split, args.snapshot_root)
    )
    report["peak_mib"] = round(
        resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        / (1048576 if sys.platform == "darwin" else 1024),
        1,
    )
    dest = Path("storage/validation") / f"phase15-{args.split}-{uuid4().hex}.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(report, indent=2))
    print("Report", dest, "failures", report["failed"], flush=True)
    if report["failed"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
