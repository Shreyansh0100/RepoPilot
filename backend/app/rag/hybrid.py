"""Bounded code-aware candidate fusion and optional local neural ranking."""

import ast
import io
import math
import os
import re
import textwrap
import tokenize
from collections import Counter
from itertools import pairwise
from types import SimpleNamespace

from app.rag.fields import tokens
from app.rag.ranking import WORD, parts
from app.repository.priority import priority


def docstring(content):
    """Read the first suite statement even when the rest of a chunk is incomplete."""
    try:
        stream = tokenize.generate_tokens(io.StringIO(textwrap.dedent(content)).readline)
        suite = False
        for token in stream:
            if token.type == tokenize.INDENT:
                suite = True
                continue
            if suite and token.type not in {tokenize.NL, tokenize.COMMENT, tokenize.NEWLINE}:
                if token.type == tokenize.STRING:
                    value = ast.literal_eval(token.string)
                    return value[:1600] if isinstance(value, str) else ""
                return ""
    except (SyntaxError, ValueError, tokenize.TokenError, RecursionError):
        pass
    return ""


def explicit(query, symbol, path):
    raw = WORD.findall(query)
    if path in query:
        return 2
    if not symbol:
        return 0
    name = symbol.name.casefold()
    shaped = {w.casefold() for w in raw if len(parts(w)) > 1}
    shaped.update(w.casefold() for w in re.findall(r"[.`(](\w+)\b", query))
    if len(raw) == 1:
        shaped.add(raw[0].casefold())
    return int(name in shaped)


def weighted_overlap(query, document, idf):
    if not query or not document:
        return 0.0
    total = sum(idf.get(t, 1.0) for t in sorted(query))
    return sum(idf.get(t, 1.0) for t in sorted(query & document)) / total


def protect(ranked, original, count, window):
    """Reserve slots for lexical results without duplicating candidates."""
    keep = set(original[:count])
    extra = window - len(keep)
    front, rest = [], []
    for i in ranked:
        if i in keep:
            front.append(i)
        elif extra > 0:
            front.append(i)
            extra -= 1
        else:
            rest.append(i)
    return front + rest


class HybridIndex:
    def __init__(self, chunks, symbols, semantic_cache=None):
        self.chunks = chunks
        self.symbols = symbols
        self.documents = []
        self.names = []
        self.docs = []
        self.bodies = []
        self.sources = []
        self.positions = {c: i for i, c in enumerate(chunks)}
        counts = Counter()
        for i, chunk in enumerate(chunks):
            symbol = symbols.get(i)
            name = f"{symbol.owner} {symbol.name}" if symbol else ""
            doc = docstring(chunk.content) if symbol else ""
            names = set(tokens(name))
            docs = set(tokens(doc))
            body = set(tokens(chunk.content))
            self.names.append(names)
            self.docs.append(docs)
            self.bodies.append(body)
            self.sources.append(priority(chunk.file_path) == 0)
            self.documents.append(
                f"{chunk.file_path}\n{name}\n{doc}\n{chunk.content[:1800]}"
            )
            counts.update(body | names | docs)
        self.idf = {
            t: 1 + math.log((1 + len(chunks)) / (1 + count)) for t, count in counts.items()
        }
        self.semantic_cache = semantic_cache
        self.backend = None
        self.status = "disabled"
        self.error = None
        self.route = "idle"
        self.pairs = 0
        self.dense_queries = 0
        self.cross_queries = 0
        if os.getenv("REPOPILOT_LOCAL_EMBEDDER") or os.getenv("REPOPILOT_LOCAL_RERANKER"):
            try:
                from app.rag.local_models import LocalModels

                self.backend = LocalModels(self.documents, semantic_cache)
                self.status = self.backend.status
            except Exception as exc:  # noqa: BLE001 - optional dependency must fail soft
                self.status = "fallback"
                self.error = type(exc).__name__

    def rank(self, query, legacy, *, workspace=False):
        """Fuse independent documentation, code and optional neural candidates."""
        self.pairs = 0
        self.route = "lexical"
        # Direct search already has fielded v11 scores. Keep their order without models.
        if not workspace and self.backend is None:
            return legacy
        if legacy and (legacy[0].signals.get("definition") or legacy[0].signals.get("path")):
            return legacy
        if len(legacy) > 1 and legacy[0].score >= 2 * legacy[1].score:
            return legacy
        terms = set(tokens(query))
        # Recognize adjacent natural-language terms that form a code identifier.
        seq = list(tokens(query))
        compounds = {t for a, b in pairwise(seq) for t in tokens(a + b)}
        compounds &= self.idf.keys()
        base = {self.positions[h.chunk]: h for h in legacy}
        lexical_rank = {i: 1 / (10 + rank) for rank, i in enumerate(base)}
        doc_scores = {}
        features = {}
        for i in range(len(self.chunks)):
            name = weighted_overlap(terms, self.names[i], self.idf)
            if compounds & self.names[i]:
                name = min(1.0, name + 0.30)

            doc = weighted_overlap(terms, self.docs[i], self.idf)
            body = weighted_overlap(terms, self.bodies[i], self.idf)
            score = 0.62 * doc + 0.25 * name + 0.13 * body
            if score:
                doc_scores[i] = score * (1.0 if self.sources[i] else 0.65)
            features[i] = (name, doc, body)
        docs_ranked = sorted(doc_scores, key=doc_scores.get, reverse=True)[:40]
        pool = set(base) | set(docs_ranked)
        doc_rank = {i: 1 / (10 + r) for r, i in enumerate(docs_ranked)}
        dense_rank = {}
        reranked = []
        if self.backend:
            try:
                dense = self.backend.dense(query)
                self.dense_queries += bool(dense)
                if dense:
                    self.route = "dense"
                dense_rank = {i: 1 / (10 + r) for r, i in enumerate(dense)}
                pool.update(dense_rank)
            except Exception as exc:  # noqa: BLE001 - optional dependency must fail soft
                self.status = "fallback"
                self.error = type(exc).__name__
        scores = {}
        for i in pool:
            name, doc, body = features[i]
            hit = base.get(i)
            prior = hit.score / legacy[0].score if hit else 0.0
            score = (
                prior
                + 0.15 * lexical_rank.get(i, 0)
                + 0.20 * doc_rank.get(i, 0)
                + 0.40 * max(0.0, doc - 0.30)
                + 0.12 * name
                + 0.01 * body
                + 0.015 * bool(i in self.symbols and self.sources[i])
                + 7.5 * dense_rank.get(i, 0)
            )
            # Explicit symbol requests retain the existing ordering.
            if hit and hit.signals.get("definition"):
                score += 2.0 * prior
            elif hit and hit.signals.get("definition_words"):
                score += 0.45 * prior
            score += 0.10 * explicit(query, self.symbols.get(i), self.chunks[i].file_path)
            scores[i] = score
        ranked = sorted(scores, key=lambda i: (-scores[i], i))
        if self.backend and ranked:
            try:
                gap = scores[ranked[0]] - scores[ranked[1]] if len(ranked) > 1 else 1
                limit = 8 if gap >= 0.12 else 16
                if dense_rank and gap >= 0.35 and ranked[0] == next(iter(base), None):
                    limit = 0
                if limit:
                    reranked = self.backend.rerank(query, ranked[:limit])
                if reranked:
                    self.pairs = len(reranked)
                    self.route = "dense+cross" if dense_rank else "cross"
                self.cross_queries += bool(reranked)
                for r, i in enumerate(reranked):
                    scores[i] += 6.0 / (8 + r)
                ranked = sorted(scores, key=lambda i: (-scores[i], i))
            except Exception as exc:  # noqa: BLE001 - optional dependency must fail soft
                self.status = "fallback"
                self.error = type(exc).__name__
        # In offline mode preserve the established top-three candidate set.
        # Stronger neural evidence may promote previously unseen candidates.
        if not dense_rank and not reranked and len(base) >= 3:
            protected = list(base)[:3]
            others = pool.difference(protected)
            if others:
                boost = max(0.0, max(scores[i] for i in others) - min(
                    scores[i] for i in protected
                ) + 0.000001)
                for i in protected:
                    scores[i] += boost
                ranked = sorted(scores, key=lambda i: (-scores[i], i))
        # Direct search favors precision. Workspace search allows broader promotion.
        original = list(base)
        ordered = protect(ranked, original, 3, 5)
        if not workspace:
            ordered = protect(ordered, original, 8, 10)
            ordered = protect(ordered, original, 1, 1)
        if ordered != ranked:
            scores = {i: scores[j] for i, j in zip(ordered, ranked, strict=True)}
            ranked = ordered
        from app.rag.retriever import Hit

        results = []
        for i in ranked:
            signals = {key: value / legacy[0].score for key, value in base[i].signals.items()} if i in base else {}
            signals["hybrid"] = scores[i] - sum(signals.values())
            results.append(Hit(
                self.chunks[i], scores[i], signals,
                self.symbols[i].name if i in self.symbols else None,
            ))
        return results

    def telemetry(self):
        return {
            "route": self.route, "cross_pairs": self.pairs,
            "local_models": self.status, "local_model_error": self.error,
            "local_dense_queries": self.dense_queries, "local_cross_queries": self.cross_queries,
        }


def candidates(index, issue, query):
    from app.rag.fields import candidates as field_candidates
    from app.rag.retriever import Hit

    old = field_candidates(SimpleNamespace(search=index.search_legacy), issue, query)
    ranked = sorted(old, key=old.get, reverse=True)
    legacy = [Hit(c, old[c]) for c in ranked]
    text = issue if query == issue else (issue + " " + query)[:500]
    hits = index.hybrid.rank(text, legacy, workspace=True)
    if index.mode in {"v18", "v19"}:
        from app.rag.prose import rerank

        hits = rerank(index, issue, hits)
    if index.mode == "v19":
        from app.rag.grepai import fuse

        hits = fuse(index, issue, hits)
    return {h.chunk: h.score for h in hits}
