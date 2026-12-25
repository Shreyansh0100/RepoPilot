"""Compare 8.5 and 8.6 on identical Git commits without model calls."""

import argparse
import json
import math
import statistics
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from app.core.exceptions import RepoPilotError
from app.rag.retriever import Retriever
from app.repository.github import clone
from app.repository.index import RepositoryIndex

# Each query has one relevant definition. No labels are supplied to retrieval.
PROJECTS = {
    "sample": (
        "pypa/sampleproject",
        "src/sample/simple.py",
        [
            ("add_one", "add_one"),
            ("Where is add one implemented?", "add_one"),
        ],
    ),
    "requests": (
        "psf/requests",
        "src/requests/utils.py",
        [
            ("get_encoding_from_headers", "get_encoding_from_headers"),
            ("Where is getEncodingFromHeaders defined?", "get_encoding_from_headers"),
            ("should_bypass_proxies", "should_bypass_proxies"),
            ("get_auth_from_url", "get_auth_from_url"),
            ("HTTP header charset and content type defaults", "get_encoding_from_headers"),
        ],
    ),
    "fastapi": (
        "fastapi/fastapi",
        "fastapi/routing.py",
        [
            ("APIRouter add_api_route", "add_api_route"),
            ("APIRouter.include_router", "include_router"),
            ("serialize_response", "serialize_response"),
            ("serialize response data with validation", "serialize_response"),
            ("class APIRouter", "APIRouter"),
        ],
    ),
    "flask": (
        "pallets/flask",
        "src/flask/app.py",
        [
            ("dispatch_request", "dispatch_request"),
            ("Flask.dispatch_request", "dispatch_request"),
            ("Flask.make_response", "make_response"),
            ("Flask.full_dispatch_request", "full_dispatch_request"),
            ("make_response", "make_response"),
            ("dispatch request to view function", "dispatch_request"),
        ],
    ),
}


# Separate diagnostic set added after ranking weights were fixed.
DESCRIPTIVE = {
    "requests": [
        ("Where are credentials loaded from a netrc file?", "get_netrc_auth"),
        ("Detect the character encoding of JSON bytes from a BOM", "guess_json_utf"),
    ],
    "fastapi": [
        (
            "Build an HTTP handler that runs dependencies and validates the body",
            "get_request_handler",
        ),
        ("Resolve dependencies before calling a websocket endpoint", "get_websocket_app"),
    ],
    "flask": [
        ("Build a URL for an endpoint with external scheme and anchor", "url_for"),
        ("Which code invokes after request callbacks and saves the session?", "process_response"),
    ],
}


def metrics(rows, channel):
    ranks = [row[channel]["rank"] for row in rows]
    times = sorted(t for row in rows for t in row[channel]["ms"])
    if not rows:
        return {}
    return {
        "queries": len(rows),
        **{
            f"recall@{k}": round(sum(r is not None and r <= k for r in ranks) / len(rows), 4)
            for k in (1, 3, 5)
        },
        "mrr@20": round(sum(1 / r for r in ranks if r) / len(rows), 4),
        "median_ms": round(statistics.median(times), 3),
        "p95_ms": round(times[math.ceil(0.95 * len(times)) - 1], 3),
    }


def measure(search, query, path, line):
    hits = search.search(query, 20)
    times = []
    for _ in range(5):
        start = perf_counter()
        search.search(query, 20)
        times.append(round((perf_counter() - start) * 1000, 4))

    def match(c):
        return c.file_path == path and c.start_line <= line <= c.end_line

    return {
        "rank": next((i for i, h in enumerate(hits, 1) if match(h.chunk)), None),
        "indexed": any(match(c) for c in search.chunks),
        "first": hits[0].chunk.file_path if hits else None,
        "top3": [
            {
                "file": hit.chunk.file_path,
                "start": hit.chunk.start_line,
                "score": round(hit.score, 6),
                "signals": hit.signals,
            }
            for hit in hits[:3]
        ],
        "ms": times,
    }


def evaluate(repo, name):
    _, path, queries = PROJECTS[name]
    indices = {}
    info = {}
    for key, base in [("before", True), ("after", False)]:
        start = perf_counter()
        idx = RepositoryIndex(repo, legacy_limits=base)
        search = Retriever(idx, baseline=base)
        indices[key] = search
        info[key] = {
            "index_ms": round(1000 * (perf_counter() - start), 2),
            "chunks": len(search.chunks),
            "skipped": search.skipped,
            "truncated": search.truncated,
        }
    if indices["before"].commit != idx.commit:
        raise ValueError("HEAD changed between passes")
    symbols = {s.name: s.line for s in idx.symbols(path)} if path in idx.files else {}
    rows = []
    for query, target in queries + DESCRIPTIVE.get(name, []):
        line = symbols.get(target)
        row = {
            "group": "development" if (query, target) in queries else "descriptive",
            "query": query,
            "target": target,
            "line": line,
        }
        for key, engine in indices.items():
            row[key] = measure(engine, query, path, line or -1)
        rows.append(row)
    return {"commit": idx.commit, "path": path, "index": info, "rows": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", choices=[*PROJECTS, "all"], nargs="?", default="all")
    parser.add_argument("--local", type=Path, help="Use a local Git checkout for one project")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Require exact probes at rank 1 and no aggregate MRR decline",
    )
    args = parser.parse_args()
    if args.local and args.project == "all":
        parser.error("Choose one project with --local")
    names = list(PROJECTS) if args.project == "all" else [args.project]
    report = {"projects": {}, "errors": {}, "checks_failed": []}
    rows = []
    for name in names:
        url = "https://github.com/" + PROJECTS[name][0]
        print(f"\n{name}  {url}", flush=True)
        try:
            with TemporaryDirectory(prefix="rp86-") as tmp:
                result = evaluate(args.local or clone(url, Path(tmp)), name)
        except (RepoPilotError, OSError, ValueError) as exc:
            report["errors"][name] = type(exc).__name__
            print("Unavailable:", type(exc).__name__)
            continue
        report["projects"][name] = result
        print(result["commit"][:12], "  8.5 → 8.6   (– = outside top 20)")
        for row in result["rows"]:
            old, new = row["before"]["rank"], row["after"]["rank"]
            note = (
                "missing symbol"
                if not row["line"]
                else "outside index"
                if not row["after"]["indexed"]
                else ""
            )
            print(f"  {old or '–':>3} → {new or '–':>3}   {row['query']}  {note}")
            if not row["line"] or (
                row["query"]
                in {
                    row["target"],
                    "APIRouter add_api_route",
                    "APIRouter.include_router",
                    "Flask.full_dispatch_request",
                    "Flask.dispatch_request",
                    "Flask.make_response",
                    "class APIRouter",
                }
                and new != 1
            ):
                report["checks_failed"].append([name, row["query"]])
        rows.extend(result["rows"])
    summary = {key: metrics(rows, key) for key in ("before", "after")}
    report["summary"] = summary
    report["groups"] = {
        group: {
            key: metrics([r for r in rows if r["group"] == group], key)
            for key in ("before", "after")
        }
        for group in ("development", "descriptive")
    }
    for group, pair in report["groups"].items():
        if pair["after"]:
            print(group, "Recall@1", pair["before"]["recall@1"], "→", pair["after"]["recall@1"])

    if rows and summary["after"]["mrr@20"] < summary["before"]["mrr@20"]:
        report["checks_failed"].append("MRR declined")
    out = Path(__file__).resolve().parents[2] / "storage" / "retrieval"
    out.mkdir(parents=True, exist_ok=True)
    file = out / (uuid4().hex + ".json")
    with file.open("x") as f:
        json.dump(report, f, indent=2)
    print(json.dumps(summary, indent=2), "\nReport", file)
    if report["errors"]:
        raise SystemExit("Incomplete benchmark. Check GitHub access or use --local.")
    if report["checks_failed"]:
        print("Review:", report["checks_failed"])
        if args.strict:
            raise SystemExit(2)


if __name__ == "__main__":
    main()
