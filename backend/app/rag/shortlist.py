"""Bounded file selection for one prose query on a large committed Python tree."""

import re
from copy import copy
from functools import lru_cache

from app.core.exceptions import ValidationError
from app.rag.fields import tokens
from app.rag.prose import RELATED
from app.rag.relationships import intent
from app.repository.priority import priority

BOUNDARY = re.compile(r"(?m)^[ \t]*(?:async +)?(?:def|class) +(\w+)")
SCAN = 16_000_000


def focus(repo, query):
    if (
        len(query.split()) < 4
        or intent(query)
        or re.search(r'[_/\\`"\[\]()#]|\w\.\w|:\d|[a-z][A-Z]', query)
    ):
        return repo
    if sum(e.size for e in repo.files.values()) < 1_800_000:
        return repo
    view = copy(repo)
    entries = sorted(repo.files.values(), key=lambda e: (priority(e.path), e.path))
    view.files = {e.path: e for e in entries if e.path.endswith((".py", ".pyi"))}
    if not view.files:
        return repo
    view.prefetch(SCAN)
    literal = set(tokens(query))
    expanded = set().union(*(RELATED.get(t, ()) for t in literal)) - literal

    @lru_cache(maxsize=24000)
    def norm(word):
        return tuple(tokens(word))

    def words(text):
        return {t for w in re.findall("[a-zA-Z]{2,}", text) for t in norm(w)}

    def score(seq):
        return len(seq & literal) + 0.55 * len(seq & expanded)

    scores = {}
    for path, entry in view.files.items():
        if entry.oid not in getattr(view, "_blobs", {}):
            continue
        try:
            text = view.read(path)
        except ValidationError:
            continue
        best = 0
        path_score = score(words(path))
        starts = list(BOUNDARY.finditer(text))
        for j, match in enumerate(starts):
            end = starts[j + 1].start() if j + 1 < len(starts) else len(text)
            section = text[match.end() : min(end, match.end() + 650)]
            body = words(section)
            name = words(match[1])
            best = max(best, score(name | body) + score(name) + 0.6 * path_score)
        scores[path] = best
    ordered = sorted(repo.files, key=lambda p: (p not in query, priority(p), -scores.get(p, 0)))
    view.files = {p: repo.files[p] for p in ordered}
    return view
