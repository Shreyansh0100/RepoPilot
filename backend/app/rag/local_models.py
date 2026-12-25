"""Optional CPU-only local models. Runtime never downloads weights."""

import hashlib
import math
import os
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path

from app.rag.embeddings import encode


def local_path(variable):
    value = os.getenv(variable)
    if not value:
        return None
    path = Path(value).expanduser().resolve()
    if not path.is_dir():
        raise ValueError(f"{variable} must be an existing local model directory")
    return path


@lru_cache(maxsize=8)
def identity(path):
    # The same model path may be updated. Hash actual configuration and weights.
    digest = hashlib.sha256()
    for name in sorted(path.rglob("*")):
        if name.is_file() and name.suffix in {".json", ".safetensors", ".txt", ".model"}:
            digest.update(str(name.relative_to(path)).encode())
            with name.open("rb") as f:
                for block in iter(lambda: f.read(1024 * 1024), b""):
                    digest.update(block)
    return digest.hexdigest()


def trim_cache(cache):
    if cache is not None and cache.exists():
        with closing(sqlite3.connect(cache)) as db, db:
            db.execute(
                "DELETE FROM vectors WHERE rowid IN "
                "(SELECT rowid FROM vectors ORDER BY rowid DESC LIMIT -1 OFFSET 12000)"
            )


class LocalEncoder:
    def __init__(self, path):
        from sentence_transformers import SentenceTransformer

        self.model = "local-bge:" + identity(path)
        self.client = SentenceTransformer(
            str(path), device="cpu", local_files_only=True, trust_remote_code=False,
            model_kwargs={"use_safetensors": True},
        )
        self.client.max_seq_length = 384

    def embed(self, texts):
        return self.client.encode(
            texts, batch_size=16, normalize_embeddings=True, show_progress_bar=False,
        ).tolist()


@lru_cache(maxsize=1)
def shared_encoder(path):
    return LocalEncoder(path)


@lru_cache(maxsize=1)
def shared_cross(path):
    from sentence_transformers import CrossEncoder

    return CrossEncoder(
        str(path), device="cpu", max_length=384,
        local_files_only=True, trust_remote_code=False,
        model_kwargs={"use_safetensors": True},
    )


class LocalModels:
    def __init__(self, documents, cache):
        embedder = local_path("REPOPILOT_LOCAL_EMBEDDER")
        reranker = local_path("REPOPILOT_LOCAL_RERANKER")
        self.encoder = None
        self.cross = None
        self.documents = documents
        self.vectors = []
        if embedder:
            self.encoder = shared_encoder(embedder)
            # Bound CPU and memory by the existing maximum indexed chunks.
            self.vectors = encode(documents, self.encoder, cache) if documents else []
            import numpy as np

            self.vectors = np.asarray(self.vectors, dtype=np.float32)
            trim_cache(cache)
        if reranker:
            self.cross = shared_cross(reranker)
        self.status = "dense+cross" if embedder and reranker else "dense" if embedder else "cross"

    def dense(self, query):
        if not len(self.vectors):
            return []
        q = self.encoder.embed(["Represent this sentence for searching relevant passages: " + query])[0]
        import numpy as np

        scores = self.vectors @ np.asarray(q, dtype=np.float32)
        if not np.isfinite(scores).all():
            raise ValueError("Nonfinite embedding score")
        return np.argsort(-scores, kind="stable")[:40].tolist()

    def rerank(self, query, candidates):
        if not self.cross:
            return []
        logits = self.cross.predict(
            [(query, self.documents[i]) for i in candidates],
            batch_size=8, show_progress_bar=False,
        )
        values = [float(x) for x in logits]
        if len(values) != len(candidates) or not all(math.isfinite(s) for s in values):
            raise ValueError("Invalid cross-encoder scores")
        return [i for i, _ in sorted(zip(candidates, values, strict=True), key=lambda p: -p[1])]
