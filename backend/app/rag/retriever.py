"""Commit-scoped retrieval with exact cosine search and reciprocal rank fusion."""

import os
from bisect import bisect_left
from dataclasses import dataclass, field
from pathlib import Path

from app.core.exceptions import ExternalServiceError, ValidationError
from app.rag.chunker import CodeChunk, CodeChunker
from app.rag.embeddings import Encoder, SparseIndex, encode, normalize
from app.rag.ranking import CodeSignals, definitions
from app.repository.index import RepositoryIndex
from app.repository.priority import priority


@dataclass(frozen=True)
class Hit:
    chunk: CodeChunk
    score: float
    signals: dict[str, float] = field(default_factory=dict)
    symbol: str | None = None


class Retriever:
    def __init__(
        self,
        index: RepositoryIndex,
        encoder: Encoder | None = None,
        cache: Path | None = None,
        *,
        baseline: bool = False,
        max_bytes: int = 2_000_000,
        max_chunks: int = 1500,
        memo=None,
        ordered=False,
        enhanced: bool | None = None,
        mode: str | None = None,
        semantic_cache: Path | None = None,
    ):
        self.commit = index.commit
        self.mcp: dict = {}
        self.truncated = index.truncated
        self.chunks: list[CodeChunk] = []
        self.skipped = 0
        if mode is None:
            mode = ("v11" if enhanced else "v10") if enhanced is not None else os.getenv("REPOPILOT_RETRIEVAL", "v10")
        if mode == "v19" and not baseline:
            self.source = index
        self.relations = None
        if mode in {"v14", "v15", "v18", "v19"} and not baseline:
            from app.rag.relationships import Relations

            self.relations = Relations(self.chunks)
        chunker = CodeChunker()
        self.code = CodeSignals()
        self.baseline = baseline
        entries = list(index.files.values())
        if not baseline and not ordered:
            entries.sort(key=lambda e: priority(e.path))
        for entry in entries:
            if entry.size > max_bytes or len(self.chunks) >= max_chunks:
                self.truncated = True
                if not baseline and len(self.chunks) < max_chunks:
                    continue
                break
            max_bytes -= entry.size
            if len(entry.path.encode()) > 1024:
                self.skipped += 1
                continue
            try:
                text = index.read(entry.path)
            except ValidationError:
                self.skipped += 1
                continue
            chunks = (
                memo.split(chunker, entry, text) if memo else chunker.chunk_file(entry.path, text)
            )
            if self.relations and entry.path.endswith((".py", ".pyi")) and chunks:
                self.relations.sources[entry.path] = text
            room = max_chunks - len(self.chunks)
            if not baseline:
                table = definitions(entry.path, text)
                lines = sorted(table)
                for i, chunk in enumerate(chunks[:room], len(self.chunks)):
                    j = bisect_left(lines, chunk.start_line)
                    symbol = (
                        table[lines[j]] if j < len(lines) and lines[j] <= chunk.end_line else None
                    )
                    self.code.add(i, chunk, symbol)
            self.chunks.extend(chunks[:room])
            if len(chunks) > room:
                self.truncated = True
                break
        docs = [c.document() for c in self.chunks]
        self.sparse = SparseIndex(docs)
        from app.rag.fields import FieldIndex

        enhanced = mode in {"v11", "v12", "v14", "v15", "v18", "v19"}
        self.enhanced = enhanced and not baseline
        self.fields = FieldIndex(self.chunks, self.code.symbols) if self.enhanced else None
        self.mode = mode if self.enhanced else "v10"
        self.hybrid = None
        if self.mode in {"v12", "v14", "v15", "v18", "v19"}:
            from app.rag.hybrid import HybridIndex

            self.hybrid = HybridIndex(self.chunks, self.code.symbols, semantic_cache)
        self.anchors = None
        if self.mode in {"v15", "v18", "v19"}:
            from app.rag.anchors import AnchorIndex

            self.anchors = AnchorIndex(self.chunks, self.hybrid)
        self.encoder = encoder
        self.dense = encode(docs, encoder, cache) if encoder else []

    def search(self, query: str, k: int = 5) -> list[Hit]:
        if not query.strip() or len(query) > 500 or not 1 <= k <= 20:
            raise ValidationError()
        hits = self.search_legacy(query, 40 if self.hybrid else k)
        if self.hybrid:
            hits = self.hybrid.rank(query, hits)
        if self.mode in {"v18", "v19"}:
            from app.rag.prose import rerank

            hits = rerank(self, query, hits)
        if self.mode == "v19":
            from app.rag.grepai import fuse

            hits = fuse(self, query, hits)
        if self.relations:
            hits = self.relations.boost(query, hits)
        if self.anchors and self.relations.last["status"] == "inactive":
            hits = self.anchors.promote(query, hits)
        return hits[:k]

    def search_legacy(self, query: str, k: int = 20) -> list[Hit]:
        if not query.strip() or len(query) > 500 or not 1 <= k <= 40:
            raise ValidationError()
        lexical = self.sparse.scores(query)
        signals = (
            self.code.scores(query, len(lexical)) if not self.baseline else [{} for _ in lexical]
        )
        for i, value in enumerate(lexical):
            if value > 0:
                signals[i]["tfidf"] = value
        if self.encoder and self.dense:
            response = self.encoder.embed([query])
            if len(response) != 1 or len(response[0]) != len(self.dense[0]):
                raise ExternalServiceError()
            q = normalize(response[0])
            semantic = [sum(a * b for a, b in zip(q, row, strict=True)) for row in self.dense]
            for i in range(len(signals)):
                signals[i].pop("tfidf", None)
            for label, channel in (("lexical_rrf", lexical), ("dense_rrf", semantic)):
                ranked = sorted(range(len(channel)), key=channel.__getitem__, reverse=True)
                for rank, idx in enumerate(ranked, 1):
                    if channel[idx] > 0:
                        signals[idx][label] = 30 / (60 + rank)
        if self.fields:
            for i, value in self.fields.score(query).items():
                signals[i]["field_bm25"] = value
        hits = []
        for i, values in enumerate(signals):
            if not values:
                continue
            symbol = self.code.symbols.get(i)
            hits.append(
                Hit(self.chunks[i], sum(values.values()), values, symbol.name if symbol else None)
            )
        hits.sort(key=lambda h: -h.score)
        return hits[:k]
