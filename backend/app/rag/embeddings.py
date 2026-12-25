"""Local TF-IDF vectors and optional cached dense embeddings."""

import hashlib
import math
import re
import sqlite3
import struct
from collections import Counter
from contextlib import closing
from pathlib import Path
from typing import Protocol

from app.core.config import Settings
from app.core.exceptions import ExternalServiceError
from app.llm.policy import require_paid

STOP = {
    "a",
    "an",
    "is",
    "the",
    "where",
    "how",
    "does",
    "do",
    "what",
    "in",
    "of",
    "to",
    "for",
    "and",
    "are",
    "this",
    "i",
    "can",
}


def terms(text: str) -> Counter[str]:
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text).casefold()
    return Counter(w for w in re.findall(r"[^\W_]+", words) if w not in STOP)


class SparseIndex:
    def __init__(self, documents: list[str]):
        counts = [terms(doc) for doc in documents]
        df = Counter(word for row in counts for word in row)
        self.idf = {w: 1 + math.log((1 + len(counts)) / (1 + n)) for w, n in df.items()}
        self.rows = [self.vector(row) for row in counts]

    def vector(self, counts: Counter[str]) -> dict[str, float]:
        weights = {w: (1 + math.log(n)) * self.idf[w] for w, n in counts.items() if w in self.idf}
        norm = math.hypot(*weights.values()) or 1
        return {w: v / norm for w, v in weights.items()}

    def scores(self, query: str) -> list[float]:
        q = self.vector(terms(query))
        return [sum(row.get(w, 0) * v for w, v in q.items()) for row in self.rows]


class Encoder(Protocol):
    model: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class OpenAIEncoder:
    model = "text-embedding-3-small"

    def __init__(self, settings: Settings):
        require_paid(settings)
        from langchain_openai import OpenAIEmbeddings

        self.client = OpenAIEmbeddings(
            model=self.model,
            api_key=settings.openai_api_key,
            timeout=settings.llm_timeout,
            max_retries=2,
            check_embedding_ctx_length=False,
        )

    def embed(self, texts: list[str]) -> list[list[float]]:
        try:
            return self.client.embed_documents(texts)
        except Exception as exc:
            raise ExternalServiceError() from exc


def normalize(row: list[float]) -> list[float]:
    norm = math.hypot(*row)
    if not norm or not math.isfinite(norm):
        raise ExternalServiceError()
    return [x / norm for x in row]


def encode(documents: list[str], encoder: Encoder, cache: Path | None) -> list[list[float]]:
    """Reuse unchanged documents across commits. Cache only hashes and vectors."""
    keys = [hashlib.sha256((encoder.model + "\0" + d).encode()).digest() for d in documents]
    with closing(sqlite3.connect(str(cache) if cache else ":memory:")) as db:
        db.execute("CREATE TABLE IF NOT EXISTS vectors (key BLOB PRIMARY KEY, value BLOB)")
        rows = {}
        missing = {}
        for key, doc in zip(keys, documents, strict=True):
            hit = db.execute("SELECT value FROM vectors WHERE key=?", (key,)).fetchone()
            if hit:
                rows[key] = normalize([v[0] for v in struct.iter_unpack("<d", hit[0])])
            else:
                missing[key] = doc
        items = list(missing)
        for i in range(0, len(items), 32):
            batch = items[i : i + 32]
            vectors = encoder.embed([missing[k] for k in batch])
            if len(vectors) != len(batch):
                raise ExternalServiceError()
            with db:
                for k, vector in zip(batch, vectors, strict=True):
                    rows[k] = normalize(vector)
                    db.execute(
                        "INSERT OR REPLACE INTO vectors VALUES (?,?)",
                        (k, struct.pack(f"<{len(vector)}d", *vector)),
                    )
        if len({len(row) for row in rows.values()}) > 1:
            raise ExternalServiceError()
        return [rows[k] for k in keys]
