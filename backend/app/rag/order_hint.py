"""Conservative source-order hints from resolved Python calls in a shared scope."""

import re

from app.core.exceptions import ValidationError
from app.rag.chunker import CodeChunker
from app.rag.fields import tokens
from app.rag.prose import RELATED
from app.rag.relationships import Graph
from app.rag.retriever import Hit
from app.repository.priority import priority


def ordered_call(index, query, candidates):
    parts = re.split(r"\b(before|after)\b", query.lower())
    if len(parts) != 3:
        return None
    target, direction, anchor = parts
    left, right = set(tokens(target)), set(tokens(anchor))
    if not left or len(right) < 2:
        return None
    # Rebuild full function boundaries for candidate files, including partial native files.
    sources = {}
    chunks = []
    budget = 3_000_000
    paths = [h.chunk.file_path for h in candidates]
    related_paths = [
        p for p in index.source.files if p.endswith(".py") and left.intersection(tokens(p))
    ]
    for path in dict.fromkeys(paths[:6] + sorted(related_paths)[:12] + paths[6:]):
        if not path.endswith(".py") or priority(path) != 0 or len(sources) >= 24:
            continue
        try:
            text = index.source.read(path)
        except ValidationError:
            continue
        size = len(text.encode())
        if size > budget:
            continue
        budget -= size
        sources[path] = text
        chunks.extend(CodeChunker().chunk_file(path, text))
    graph = Graph(chunks, sources)
    choices = {}
    for edges in graph.forward.values():
        calls = [e for e in edges if e.kind == "call"][:128]
        anchors = []
        for e in calls:
            words = set(tokens(e.target.split(".")[-1]))
            # Require one exact match and a second distinct literal or related term.
            if any(
                (words - {t})
                & ((right - {t}) | set().union(*(RELATED.get(x, ()) for x in right - {t})))
                for t in words & right
            ):
                anchors.append(e)
        for a in anchors:
            for e in calls:
                if (
                    e.target == a.target
                    or e.line == a.line
                    or (direction == "before") != (e.line < a.line)
                ):
                    continue
                name = e.target.split(".")[-1]
                terms = list(tokens(name))
                # A verb alone at the start of a multi-term function is too ambiguous.
                matches = left.intersection(terms)
                if len(terms) > 1 and not matches.intersection(terms[1:]):
                    continue
                if matches and graph.nodes.get(e.target) is not None:
                    choices[e.target] = len(matches)
    if graph.partial or not choices:
        return None
    winners = [k for k, v in choices.items() if v == max(choices.values())]
    if len(winners) != 1:
        return None
    key = winners[0]
    return Hit(chunks[graph.nodes[key]], 0, {"ordered_call": 1.0}, key.split(".")[-1])
