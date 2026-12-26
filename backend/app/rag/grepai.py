"""Map semantic intervals to committed chunks, then fuse rank positions."""

import re
from dataclasses import replace
from time import monotonic

from app.rag import grepai_mcp
from app.rag.chunker import CodeChunker
from app.rag.fields import tokens
from app.rag.grepai_index import ready
from app.rag.ranking import definitions
from app.rag.relationships import intent
from app.rag.retriever import Hit


def field(row, *names):
    return next((row[k] for k in names if k in row), None)


def evidence(repo, root, files, rows, query):
    found = {}
    loaded = {}
    words = set(tokens(query))
    for item in rows[:20]:
        if not isinstance(item, dict):
            continue
        row = item.get("chunk", item)
        if not isinstance(row, dict):
            continue
        path = field(row, "file_path", "path", "file", "filePath", "FilePath")
        start = field(row, "start_line", "start", "startLine", "StartLine")
        end = field(row, "end_line", "end", "endLine", "EndLine")
        span = row.get("lines")
        if (
            start is None
            and end is None
            and isinstance(span, str)
            and re.fullmatch(r"\d{1,7}-\d{1,7}", span)
        ):
            start, end = map(int, span.split("-"))
        if not isinstance(path, str) or type(start) is not int or type(end) is not int:
            continue
        path = path.removeprefix(str(root) + "/").removeprefix("./")
        if (
            path not in repo.files
            or files.get(path) != repo.files[path].oid
            or not 1 <= start <= end <= start + 512
        ):
            continue
        if path not in loaded:
            text = repo.read(path)
            loaded[path] = (
                len(text.splitlines()),
                CodeChunker().chunk_file(path, text),
                definitions(path, text),
            )
        count, chunks, defs = loaded[path]
        if end > count:
            continue
        choices = []
        for c in chunks:
            if c.start_line > end or c.end_line < start:
                continue
            name = next((d.name for n, d in defs.items() if c.start_line <= n <= c.end_line), None)
            overlap = min(c.end_line, end) - max(c.start_line, start) + 1
            value = (
                2 * len(words.intersection(tokens(name or "")))
                + len(words.intersection(tokens(c.content)))
                + overlap / (end - start + 1)
            )
            choices.append((value, c, name))
        if choices:
            _, chunk, name = max(choices, key=lambda x: x[0])
            found.setdefault(chunk, Hit(chunk, 0, {}, name))
    return list(found.values())


def combine(native, semantic, hint=None):
    """Bound the influence of uncalibrated semantic ranks."""
    records = {}
    priorities = {}
    signals = {}
    for pos, h in enumerate(native, 1):
        records[h.chunk] = h
        priorities[h.chunk] = float(pos)
        signals[h.chunk] = {"native_rank": float(pos)}
    for pos, h in enumerate(semantic, 1):
        c = h.chunk
        if c not in records:
            records[c] = h
            priorities[c] = 6.5 + 2 * (pos - 1)
            signals[c] = {}
        else:
            # Corroboration may advance a native candidate by at most one place.
            priorities[c] -= 1.35 * 11 / (10 + pos)
        signals[c]["grepai_rank"] = float(pos)
    if hint:
        records.setdefault(hint.chunk, hint)
        priorities[hint.chunk] = -1
        signals.setdefault(hint.chunk, {})["ordered_call"] = 1.0
    order = sorted(records, key=priorities.get)
    return [
        replace(records[c], score=1 / (10 + pos), signals={**records[c].signals, **signals[c]})
        for pos, c in enumerate(order, 1)
    ]


def fuse(index, query, hits):
    if index.mode != "v19":
        return hits
    if (
        intent(query)
        or len(query.split()) < 3
        or re.search(r'[_/\\`"\[\]()#]|\w\.\w|:\d|[a-z][A-Z]', query)
    ):
        index.mcp = {"status": "native_explicit"}
        return hits
    start = monotonic()
    try:
        root, record = ready(index.commit)
        rows = grepai_mcp.search(root, query)
        semantic = evidence(index.source, root, record["files"], rows, query)
        index.mcp = {
            "status": "used" if semantic else "no_verified_hits",
            "received": len(rows),
            "verified": len(semantic),
            "exported": len(record["files"]),
        }
        if not semantic:
            return hits
        from app.rag.order_hint import ordered_call

        hint = ordered_call(index, query, [*hits[:12], *semantic, *hits[12:24]])
        index.mcp["order_hint"] = hint.symbol if hint else None
        index.mcp["semantic_locations"] = [
            (h.chunk.file_path, h.chunk.start_line, h.chunk.end_line) for h in semantic
        ]
        return combine(hits, semantic, hint)
    except Exception as exc:  # noqa: BLE001 - optional subprocess boundary
        # Keep untrusted tool errors and source text out of telemetry.
        index.mcp = {"status": "fallback", "reason": type(exc).__name__}
        return hits
    finally:
        index.mcp["ms"] = round(1000 * (monotonic() - start), 2)
