"""Paired definition-line localization. Keep labels out of the ranker."""

import ast
import json
import os
from pathlib import Path

from app.rag.retriever import Retriever
from app.validation.compare14 import evidence
from app.validation.compare15 import position
from app.validation.generalization import TASKS, snapshot
from app.validation.suites15 import digest

FRESH = {
    "httpcore": [
        (
            "_models",
            "include_request_headers",
            "Where are the default host and body size headers added before transmission?",
        ),
        (
            "_models",
            "enforce_bytes",
            "Reject non ASCII strings when converting input into raw bytes",
        ),
        (
            "_models",
            "origin",
            "Determine the port from the scheme when the URL leaves it unspecified",
        ),
        (
            "_utils",
            "is_socket_readable",
            "How does the client detect whether a socket has incoming data without waiting?",
        ),
        (
            "_sync/connection_pool",
            "_assign_requests_to_connections",
            "Pair queued requests with available connections and evict idle ones",
        ),
        (
            "_sync/http11",
            "_send_request_body",
            "Stream the outgoing payload and signal the end of the message",
        ),
    ],
    "structlog": [
        (
            "_config",
            "configure_once",
            "Warn a caller who tries to initialize logging a second time",
        ),
        (
            "_config",
            "reset_defaults",
            "Undo changes to the global logger configuration during tests",
        ),
        (
            "contextvars",
            "get_merged_contextvars",
            "Combine context local values with fields bound to the logger",
        ),
        (
            "contextvars",
            "clear_contextvars",
            "Remove all request scoped fields at the start of the next request",
        ),
        (
            "processors",
            "_json_fallback_handler",
            "How are objects that cannot be serialized by the JSON encoder represented?",
        ),
        (
            "processors",
            "_figure_out_exc_info",
            "Normalize an exception instance or a flag into a traceback tuple",
        ),
    ],
    "pydantic_settings": [
        (
            "main",
            "settings_customise_sources",
            "Where can I change the precedence of environment variables and secrets files?",
        ),
        (
            "main",
            "_settings_restore_init_kwarg_names",
            "Restore the original keyword spellings passed by the caller",
        ),
        (
            "sources/providers/env",
            "explode_env_vars",
            "Turn environment keys with a delimiter into nested dictionaries",
        ),
        (
            "sources/base",
            "decode_complex_value",
            "Parse a structured field from JSON unless decoding is disabled",
        ),
        (
            "sources/utils",
            "_parse_env_none_str",
            "Treat a configurable text sentinel in environment values as null",
        ),
        (
            "main",
            "run_subcommand",
            "Run the selected child command and report a missing entry point",
        ),
    ],
}
DEF = json.loads(Path(__file__).with_name("descriptions15.json").read_text())
MODES = ("v10", "v15", "v18")


def gold(repo, path, symbol):
    lines = [
        n.lineno
        for n in ast.walk(ast.parse(repo.read(path)))
        if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == symbol
    ]
    if len(lines) != 1:
        raise ValueError(f"Target drift {path} {symbol}")
    return [(path, lines[0])]


def evaluate(tasks):
    rows = []
    sources = {}
    for name, questions in tasks.items():
        repo = snapshot(name)
        sources[name] = repo.commit
        batch = []
        for f, s, q in questions:
            path = f if f.endswith(".py") else f"{name}/{f}.py"
            target = gold(repo, path, s)
            batch.append({"query": q, "target": target, "direct": {}, "workspace": {}})
        for mode in MODES:
            for direct in (True, False):
                index = Retriever(
                    repo,
                    mode=mode,
                    max_bytes=2000000 if direct else 8000000,
                    max_chunks=1500 if direct else 6000,
                )
                if index.mode != mode:
                    raise ValueError("Unexpected ranker")
                for row in batch:
                    query = row["query"]
                    row["direct" if direct else "workspace"][mode] = position(
                        evidence(index, query, direct)[:10], row["target"]
                    )
                del index
        rows.extend(batch)
    summary = {}
    for route in ("direct", "workspace"):
        summary[route] = {}
        for mode in MODES:
            ranks = [r[route][mode] for r in rows]
            summary[route][mode] = [
                sum(0 < (rank or 11) <= k for rank in ranks) for k in (1, 5, 10)
            ]
    return {"fingerprint": digest(tasks), "sources": sources, "summary": summary, "rows": rows}


if __name__ == "__main__":
    if any(os.environ.get(k) for k in ("REPOPILOT_LOCAL_EMBEDDER", "REPOPILOT_LOCAL_RERANKER")):
        raise SystemExit("Unset model paths for offline evaluation")
    print(
        json.dumps(
            {
                k: evaluate(v)
                for k, v in [("audit18", TASKS), ("older20", DEF), ("transfer18", FRESH)]
            },
            indent=2,
        )
    )
