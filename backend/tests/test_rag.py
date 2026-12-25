import json
import subprocess
import sys

import pytest

from app.core.exceptions import ExternalServiceError, ValidationError
from app.rag.answer import Answer, generate
from app.rag.chunker import CodeChunker
from app.rag.cli import main
from app.rag.embeddings import encode, normalize
from app.rag.retriever import Retriever
from app.repository.index import RepositoryIndex


def commit(repo):
    for args in [
        ["add", "."],
        ["-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-m", "snapshot"],
    ]:
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "auth.py").write_text(
        "import time\n@audit\nasync def refreshToken():\n    return time.time()\n"
    )
    (tmp_path / "ui.ts").write_text("const color = 'blue'")
    (tmp_path / ".env").write_text("secretword")
    (tmp_path / "data.bin").write_bytes(b"\x00abc")
    commit(tmp_path)
    return tmp_path


def test_definitions_and_lines(repo):
    r = Retriever(RepositoryIndex(repo))
    hit = r.search("refresh_token", 1)[0].chunk
    assert (hit.file_path, hit.start_line, hit.end_line) == ("auth.py", 2, 4)
    assert hit.content.startswith("@audit")
    assert r.skipped == 1 and not r.search("secretword")


def test_overlap_and_invalid_python():
    chunks = CodeChunker(3, 1).chunk_file("bad.py", "def (\n2\n3\n4\n5")
    assert [(c.start_line, c.end_line) for c in chunks] == [(1, 3), (3, 5)]


def test_long_unicode():
    text = "🐍" * 40
    chunks = CodeChunker(max_bytes=9).chunk_file("a.js", text)
    assert "".join(c.content for c in chunks) == text
    assert all(len(c.content.encode()) <= 9 for c in chunks)


def test_limits(repo):
    idx = RepositoryIndex(repo)
    assert Retriever(idx, max_bytes=1).truncated
    r = Retriever(idx, max_chunks=1)
    assert r.truncated and len(r.chunks) == 1
    for query, k in [("", 1), ("x" * 501, 1), ("x", 21)]:
        with pytest.raises(ValidationError):
            r.search(query, k)


class FakeEncoder:
    model = "fixture"

    def __init__(self):
        self.calls = []

    def embed(self, texts):
        self.calls.extend(texts)
        return [
            [1.0, 0.0] if "refreshToken" in t or t == "renew login" else [0.0, 1.0] for t in texts
        ]


def test_semantic_cache_and_commit(repo, tmp_path):
    cache = tmp_path.parent / "vectors.sqlite"
    encoder = FakeEncoder()
    idx = RepositoryIndex(repo)
    first = Retriever(idx, encoder, cache)
    assert first.search("renew login")[0].chunk.start_line == 2
    encoder.calls.clear()
    Retriever(idx, encoder, cache)
    assert not encoder.calls
    (repo / "ui.ts").write_text("const size = 10")
    commit(repo)
    second = Retriever(RepositoryIndex(repo), encoder, repo.parent / "vectors.sqlite")
    assert second.commit != first.commit
    assert encoder.calls == ["ui.ts\nconst size = 10"]
    assert first.search("blue")[0].chunk.file_path == "ui.ts"


@pytest.mark.parametrize("row", [[], [0, 0], [float("nan")], [float("inf")]])
def test_bad_vector(row):
    with pytest.raises(ExternalServiceError):
        normalize(row)


def test_batching():
    e = FakeEncoder()
    docs = [str(i) for i in range(70)]
    assert len(encode(docs + docs, e, None)) == 140
    assert e.calls == docs


class Provider:
    def __init__(self, ids):
        self.ids = ids
        self.calls = 0

    async def structured(self, system, user, schema):
        self.calls += 1
        assert schema is Answer and json.loads(user)["excerpts"][0]["id"] == 1
        return Answer(supported=True, answer="In auth.py", citations=self.ids)


async def test_grounding(repo):
    hits = Retriever(RepositoryIndex(repo)).search("refresh")
    p = Provider([1])
    assert not (await generate("refresh", [], p, 8000)).supported
    assert p.calls == 0
    assert (await generate("refresh", hits, p, 8000)).citations == [1]
    with pytest.raises(ValidationError):
        await generate("refresh", hits, p, 1)
    for ids in [[], [2]]:
        with pytest.raises(ExternalServiceError):
            await generate("refresh", hits, Provider(ids), 8000)


def test_cli(repo, monkeypatch, capsys):
    (repo / "auth.py").write_text("uncommitted")
    monkeypatch.setattr(sys, "argv", ["rag", "--local", str(repo), "refresh"])
    main()
    output = json.loads(capsys.readouterr().out)
    assert output["mode"] == "tfidf"
    assert "refreshToken" in output["results"][0]["chunk"]["content"]
