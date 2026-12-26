"""Bounded two-stage retrieval for Studio, with optional embedding reranking."""

import ast
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from dataclasses import asdict
from pathlib import Path, PurePosixPath

from app.rag.chunker import CodeChunk
from app.rag.embeddings import encode
from app.rag.retriever import Retriever
from app.repository.priority import priority


def path_order(path, text):
    tokens = set(re.findall("[a-z0-9]+", text.lower())) - {
        "src",
        "py",
        "in",
        "to",
        "a",
        "test",
        "the",
    }
    terms = set(re.findall("[a-z0-9]+", path.lower()))
    return (path not in text, priority(path), -len(tokens & terms), len(path), path)


class ChunkCache:
    """Reuse segmentation for identical public Git blobs across commits."""

    def __init__(self, db):
        self.db = db
        self.hits = 0
        db.execute(
            "CREATE TABLE IF NOT EXISTS chunks(k TEXT PRIMARY KEY, data TEXT, touched INTEGER)"
        )

    def split(self, chunker, entry, text):
        key = hashlib.sha256(("10:" + entry.path + "\0" + text).encode()).hexdigest()
        row = self.db.execute("SELECT data FROM chunks WHERE k=?", (key,)).fetchone()
        if row:
            self.hits += 1
            self.db.execute("UPDATE chunks SET touched=unixepoch() WHERE k=?", (key,))
            return [CodeChunk(**d) for d in json.loads(row[0])]
        chunks = chunker.chunk_file(entry.path, text)
        self.db.execute(
            "INSERT OR REPLACE INTO chunks VALUES(?,?,unixepoch())",
            (key, json.dumps([asdict(c) for c in chunks])),
        )
        return chunks


def related(index, first):
    """Find Python imports and direct callers in the indexed subset. Never import code."""
    module = PurePosixPath(first.file_path).stem
    defs = set(re.findall(r"\b(?:def|class) (\w+)", first.content))
    names = set()
    for c in index.chunks:
        if c.file_path != first.file_path or c.start_line > 150:
            continue
        for line in c.content.splitlines():
            if not line.startswith(("from ", "import ")):
                continue
            try:
                node = ast.parse(line).body[0]
            except (SyntaxError, ValueError, IndexError, RecursionError):
                continue
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names.update(n.name.split(".")[-1] for n in node.names)
                if isinstance(node, ast.ImportFrom) and node.module:
                    names.add(node.module.split(".")[-1])
    found = {}
    for c in index.chunks:
        if c.file_path == first.file_path or priority(c.file_path) != 0:
            continue
        words = set(re.findall(r"\b\w+\b", c.content))
        if (
            (defs & words and (module in words or "(" in c.content))
            or (names & set(re.findall(r"\b(?:def|class) (\w+)", c.content)))
            or PurePosixPath(c.file_path).stem in names
        ):
            found.setdefault(c.file_path, c)
        if len(found) >= 3:
            break
    return list(found.values())


def gather(repo, state, budget, encoder=None, cache: Path | None = None):
    issue = state["issue"]
    query = state["plan"]["query"]
    order = sorted(repo.files, key=lambda p: path_order(p, issue + " " + query))
    from copy import copy

    view = copy(repo)
    view.files = {p: repo.files[p] for p in order}
    import os

    if os.getenv("REPOPILOT_RETRIEVAL") in {"v18", "v19"}:
        from app.rag.shortlist import focus

        view = focus(view, issue)
    view.prefetch(8_000_000)
    if cache:
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(cache / "chunks.db" if cache else ":memory:")) as db:
        memo = ChunkCache(db)
        index = Retriever(view, max_bytes=8_000_000, max_chunks=6000, memo=memo, ordered=True,
                          semantic_cache=cache / "local-vectors.db" if cache else None)
        db.execute(
            "DELETE FROM chunks WHERE k IN (SELECT k FROM chunks ORDER BY touched DESC LIMIT -1 OFFSET 6000)"
        )
        db.commit()
    return rank(index, issue, query, budget, encoder, cache, memo.hits, len(view.files))


def rank(index, issue, query, budget, encoder=None, cache=None, hits=0, files=0):
    if index.hybrid:
        from app.rag.hybrid import candidates

        pool = candidates(index, issue, query)
    elif index.enhanced:
        from app.rag.fields import candidates

        pool = candidates(index, issue, query)
    else:
        pool = legacy_candidates(index, issue, query)
    return select(index, issue, pool, budget, encoder, cache, hits, files, query)


def legacy_candidates(index, issue, query):
    pool = {}
    for text in (issue, query):
        for pos, hit in enumerate(index.search(text, 20)):
            pool[hit.chunk] = pool.get(hit.chunk, 0) + 1 / (10 + pos)
    # Stem simple English inflections and weight definition names over call sites.
    import math
    from collections import Counter

    from app.rag.ranking import NOISE

    def words(s):
        return {
            re.sub("(?:ing|ed|s)$", "", w) if len(w) > 4 else w
            for w in re.findall("[a-z0-9]+", s.lower())
            if w not in NOISE and len(w) > 1
        }

    question = words(issue + " " + query)
    identifiers = {i: words(s.name) for i, s in index.code.symbols.items()}
    counts = Counter(w for group in identifiers.values() for w in group)
    for i, names in identifiers.items():
        common = names & question
        c = index.chunks[i]
        if common and priority(c.file_path) == 0:
            score = sum(
                math.log((1 + len(identifiers)) / counts[w]) for w in sorted(common)
            ) / math.sqrt(1 + len(names))
            pool[c] = pool.get(c, 0) + min(0.24, 0.022 * score)
    return pool


def select(index, issue, pool, budget, encoder, cache, hits, files, query=""):
    ranked = sorted(pool, key=pool.get, reverse=True)[:24]
    if encoder and ranked:
        vectors = encode(
            [c.document() for c in ranked] + [issue],
            encoder,
            cache / "vectors.db" if cache else None,
        )
        scores = {
            c: sum(a * b for a, b in zip(v, vectors[-1], strict=True))
            for c, v in zip(ranked, vectors[:-1], strict=True)
        }
        for i, c in enumerate(sorted(ranked, key=scores.get, reverse=True)):
            pool[c] += 1 / (7 + i)
    ranked.sort(key=lambda c: (c.file_path not in issue, -pool[c]))
    neighbors = related(index, ranked[0]) if ranked and ranked[0].file_path.endswith(".py") else []
    evidence = []
    seen = set()
    if index.enhanced:
        # Preserve direct matches ahead of heuristic callers and imports.
        order = [*ranked[:5], *neighbors[:1], *ranked[5:], *neighbors[1:]]
    else:
        order = [*ranked[:1], *neighbors[:1], *ranked[1:3], *neighbors[1:], *ranked[3:]]
    graph = getattr(index, "relations", None)
    if graph:
        links = graph.expand(issue, ranked)
        if graph.last["status"] == "inactive" and query and query != issue:
            links = graph.expand(query, ranked)
        if links:
            neighbors = [c for c, _, _ in links]
            order = [
                *neighbors[:3], *graph.support, *ranked[:2], *neighbors[3:], *ranked[2:]
            ]
    anchor = None
    if getattr(index, "anchors", None) and graph.last["status"] == "inactive":
        anchor = index.anchors.locate(issue)
        if anchor:
            order = [anchor.chunk, *order]
    for c in order:
        size = len(c.document().encode())
        if c in seen or size > budget:
            continue
        seen.add(c)
        budget -= size
        evidence.append({"id": len(evidence) + 1, **asdict(c)})
        if len(evidence) == 10:
            break
    return {
        "evidence": evidence,
        "partial_index": bool(index.truncated or index.skipped),
        "retrieval": {
            "ranker": index.mode,
            **({"anchor": {"kind": anchor.kind, "line": anchor.line,
                           "file": anchor.chunk.file_path}} if anchor and anchor.chunk in seen else {}),
            **({"graph": graph.last} if graph else {}),
            **(index.hybrid.telemetry() if index.hybrid else {}),
            "files": files,
            "indexed_files": len({c.file_path for c in index.chunks}),
            "chunks": len(index.chunks),
            "cache_hits": hits,
            **({"grepai": index.mcp} if index.mcp else {}),
            "mode": "hybrid" if encoder or index.mcp.get("status") == "used" or (
                index.hybrid and (index.hybrid.dense_queries or index.hybrid.cross_queries)
            ) else "lexical",
            "embedding_requests": getattr(encoder, "requests", 0),
            "related": sorted({c.file_path for c in neighbors if c in seen}),
        },
    }
