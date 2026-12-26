"""Offline paired evaluation on description-only queries, without provider calls."""

import ast
import json
import os
from importlib.metadata import distribution
from pathlib import Path
from types import SimpleNamespace

from app.rag.retriever import Retriever
from app.validation.compare14 import evidence
from app.validation.compare15 import position
from app.validation.suites15 import digest

# Freeze targets before running either ranker. One definition line per task.
TASKS = {
    "idna": [
        (
            "core",
            "check_initial_combiner",
            "Why can a domain component not start with an accent mark?",
        ),
        ("core", "check_hyphen_ok", "Reject a dash at either end of a hostname segment"),
        ("core", "check_bidi", "Enforce writing direction constraints for mixed scripts"),
        (
            "core",
            "valid_string_length",
            "Does a trailing dot change the maximum size of the whole name?",
        ),
        ("core", "check_nfc", "Reject Unicode text that is not in the required normalization form"),
        (
            "core",
            "uts46_remap",
            "Replace or discard characters using the compatibility mapping table",
        ),
    ],
    "websockets": [
        ("uri", "parse_uri", "Where is the default port chosen for a secure connection URL?"),
        ("headers", "build_host", "Format an IPv6 server address for the outgoing HTTP Host field"),
        (
            "protocol",
            "events_received",
            "Drain pending notifications from the protocol after feeding bytes",
        ),
        ("protocol", "send_ping", "Queue a heartbeat control frame for the peer"),
        ("utils", "apply_mask", "Combine payload bytes with a repeating four byte key"),
        (
            "headers",
            "validate_subprotocols",
            "Reject invalid protocol names supplied by the caller",
        ),
    ],
    "yaml": [
        ("reader", "determine_encoding", "Select a decoder by inspecting the byte order mark"),
        ("reader", "check_printable", "Locate forbidden control characters in input text"),
        (
            "constructor",
            "flatten_mapping",
            "Expand inherited entries from a merge key before constructing the dictionary",
        ),
        (
            "constructor",
            "construct_yaml_timestamp",
            "Turn a date scalar with a numeric UTC offset into a Python object",
        ),
        (
            "__init__",
            "safe_load_all",
            "Iterate over multiple documents with only basic types enabled",
        ),
        ("__init__", "scan", "Yield lexical tokens directly from an input stream"),
    ],
}


def snapshot(name):
    dist = distribution("PyYAML" if name == "yaml" else name)
    base = Path(dist.locate_file(name))
    text = {
        name + "/" + p.relative_to(base).as_posix(): p.read_text(encoding="utf8")
        for p in sorted(base.rglob("*.py"))
        if p.is_file() and not p.is_symlink()
    }
    return SimpleNamespace(
        truncated=False,
        commit=dist.version + "+" + digest(text),
        read=text.__getitem__,
        files={p: SimpleNamespace(path=p, size=len(t.encode())) for p, t in text.items()},
    )


def gold(repo, path, symbol):
    targets = [
        n.lineno
        for n in ast.walk(ast.parse(repo.read(path)))
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == symbol
    ]
    if len(targets) != 1:
        raise ValueError(f"Target drift {path} {symbol}")
    return [(path, targets[0])]


def summarize(rows):
    if not rows:
        raise ValueError("No observations")
    return {
        mode: {
            "top1": sum(r[mode] == 1 for r in rows),
            "top5": sum((r[mode] or 11) <= 5 for r in rows),
            "top10": sum(r[mode] is not None for r in rows),
            "mrr10": round(sum(1 / r[mode] for r in rows if r[mode]) / len(rows), 4),
            "unindexed": sum(not r[mode + "_indexed"] for r in rows),
        }
        for mode in ("v10", "v15")
    }


def evaluate():
    if any(os.getenv(k) for k in ("REPOPILOT_LOCAL_EMBEDDER", "REPOPILOT_LOCAL_RERANKER")):
        raise ValueError("Unset local model paths for this offline comparison")
    result = {"tasks_hash": digest(TASKS), "sources": {}, "routes": {}}
    for direct in (True, False):
        name = "direct" if direct else "workspace"
        rows = []
        for package, tasks in TASKS.items():
            repo = snapshot(package)
            result["sources"][package] = repo.commit
            batch = [
                {"question": q, "target": gold(repo, f"{package}/{file}.py", symbol)}
                for file, symbol, q in tasks
            ]
            for mode in ("v10", "v15"):
                idx = Retriever(
                    repo,
                    mode=mode,
                    max_bytes=2000000 if direct else 8000000,
                    max_chunks=1500 if direct else 6000,
                )
                if idx.mode != mode or (idx.hybrid and idx.hybrid.backend is not None):
                    raise ValueError("Unexpected retrieval configuration")
                available = [(c.file_path, c.start_line, c.end_line) for c in idx.chunks]
                for row in batch:
                    hits = evidence(idx, row["question"], direct)[:10]
                    row[mode] = position(hits, row["target"])
                    row[mode + "_indexed"] = bool(position(available, row["target"]))
                del idx
            rows.extend(batch)
        result["routes"][name] = {"n": len(rows), "summary": summarize(rows), "rows": rows}
    return result


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2))
