"""Offline concept matching for prose. Never uses repository names or evaluation labels."""

import math
import re
from collections import defaultdict
from dataclasses import replace

from app.rag.fields import tokens

GROUPS = (
    "remove delete discard drop clear erase purge",
    "get fetch retrieve read load obtain",
    "write save persist store",
    "create build construct make generate",
    "add insert append include",
    "combine merge join concatenate",
    "convert transform translate cast turn",
    "validate verify check enforce reject valid invalid",
    "allow permit enable accept",
    "stop cancel abort terminate interrupt",
    "delay sleep wait pause",
    "retry retries attempt",
    "limit maximum max cap bound",
    "minimum min lower",
    "duration deadline timeout expiration expire",
    "start begin initial first leading",
    "end last final trailing finish",
    "remaining left remainder",
    "resolve lookup locate discover find",
    "invoke call execute run dispatch",
    "exception error failure fail",
    "raise throw propagate reraise",
    "directory folder",
    "parent outer ancestor",
    "child nested inner",
    "dot period",
    "hostname host domain",
    "address addr",
    "url uri",
    "payload body data content",
    "message msg",
    "heartbeat ping keepalive",
    "notify notification event",
    "decoder decode decoding",
    "encode encoding encoder",
    "parse interpret parser",
    "format render serialize",
    "expand unpack flatten",
    "map mapping dictionary dict",
    "length size len",
    "status code",
    "authentication credentials auth",
    "timestamp datetime date",
    "charset encoding",
    "stream iterator iterate yield",
    "async asynchronous coroutine",
    "callback handler",
    "identifier name key",
    "parameter argument keyword kwarg",
    "hyphen dash",
    "unicode normalization normalize normalized",
    "detect determine identify",
    "object instance",
    "update modify change replace",
    "current active running",
    "log logging logger",
    "path filename file",
    "text string str",
    "redirect redirection",
    "source origin",
    "block prevent deny",
    "character char",
    "token lexical",
    "previous prior old",
    "default fallback",
)
RELATED = defaultdict(set)
for group in GROUPS:
    terms = set(tokens(group))
    for term in terms:
        RELATED[term].update(terms - {term})


def rerank(index, query, hits):
    from app.rag.relationships import intent
    from app.rag.retriever import Hit

    h = index.hybrid
    if (
        not hits
        or h.backend
        or index.encoder
        or len(query.split()) < 4
        or intent(query)
        or re.search(r'[_/\\`"\[\]()#]|\w\.\w|:\d|[a-z][A-Z]', query)
    ):
        return hits
    words = sorted(set(tokens(query)))
    if len(words) < 3:
        return hits
    pos = {h.positions[item.chunk]: j for j, item in enumerate(hits)}
    scored = {}
    # At least one literal term is required, so an inverted lookup is sufficient.
    variants = {term: [term, *sorted(RELATED.get(term, ()))] for term in words}
    possible = {i for term in words for i, _, _ in index.fields.postings.get(term, ())}
    for i in sorted(possible & h.symbols.keys()):
        name = h.names[i]
        docs = h.docs[i]
        body = h.bodies[i]
        if not name or not h.sources[i]:
            continue
        matches = set()
        score = 0.0
        exact = 0
        for term in words:
            best = 0.0
            key = None
            for t in variants[term]:
                if t not in body and t not in name:
                    continue
                strength = 3.0 if t in name else 2.4 if t in docs else 0.85
                strength *= math.sqrt(h.idf.get(t, 1.0)) * (1 if t == term else 0.64)
                if strength > best:
                    best, key = strength, t
            if key and key not in matches:
                matches.add(key)
                score += best
                exact += int(key == term)
        if len(matches) < 2 or not exact:
            continue
        score *= 1 + 0.14 * len(matches)
        score /= 1 + 0.0018 * len(body)
        scored[i] = score
    if not scored:
        return hits
    peak = max(scored.values())
    top = hits[0].score
    out = []
    for i in sorted(set(pos) | set(scored)):
        prior = hits[pos[i]] if i in pos else None
        addition = top * 1.15 * scored.get(i, 0) / peak
        original = prior.score if prior else 0
        signals = dict(prior.signals) if prior else {}
        signals["prose"] = addition
        out.append(
            Hit(
                h.chunks[i],
                original + addition,
                signals,
                prior.symbol if prior else h.symbols[i].name,
            )
        )
    # Keep the first two original candidates within the first five.
    out.sort(key=lambda x: -x.score)
    for original in hits[:2]:
        j = next(j for j, item in enumerate(out) if item.chunk == original.chunk)
        if j >= 5:
            item = out.pop(j)
            target = (out[2].score + out[3].score) / 2
            out.insert(
                3,
                replace(
                    item, score=target, signals={**item.signals, "reserve": target - item.score}
                ),
            )
    return out[: max(40, len(hits))]
