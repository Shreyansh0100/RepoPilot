import subprocess
from types import SimpleNamespace

import pytest

from app.rag.retriever import Retriever
from app.rag.shortlist import focus
from app.repository.index import RepositoryIndex
from app.validation.compare14 import evidence

QUESTION = "Where can I delete a stored user record?"


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "storage.py").write_text(
        'def remove_record(user):\n    """Discard the saved record for a user."""\n    return user\n'
        "def create_user(user):\n    return user\n"
    )
    (tmp_path / "other.py").write_text("def count_users(users):\n    return len(users)\n")
    for args in (
        ["init", "-q"],
        ["add", "."],
        ["-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-qm", "test"],
    ):
        subprocess.run(["git", *args], cwd=tmp_path, check=True)
    return RepositoryIndex(tmp_path)


@pytest.mark.parametrize(
    "query",
    [
        "remove_record",
        "storage.py:1",
        "Who calls remove_record?",
        "Where is the method create_user defined?",
    ],
)
def test_preserves_explicit_query(repo, query):
    assert Retriever(repo, mode="v15").search(query, 5) == Retriever(repo, mode="v18").search(
        query, 5
    )


def test_prose_evidence(repo):
    idx = Retriever(repo, mode="v18")
    hits = idx.search(QUESTION, 5)
    assert hits[0].signals["prose"] > 0
    assert hits[0].chunk.file_path == "storage.py"
    assert len({h.chunk for h in hits}) == len(hits)
    assert [h.score for h in hits] == sorted([h.score for h in hits], reverse=True)
    assert evidence(idx, QUESTION, False)[0][0] == "storage.py"


def test_selection(repo, monkeypatch):
    files = list(repo.files)
    assert focus(repo, QUESTION) is repo
    monkeypatch.setattr("app.rag.shortlist.SCAN", 16_000_000)
    repo.files["large.txt"] = SimpleNamespace(size=2500000, path="large.txt")
    view = focus(repo, QUESTION)
    assert list(repo.files) == [*files, "large.txt"]
    assert next(iter(view.files)) == "storage.py"
    assert focus(repo, "storage.py:2") is repo
    monkeypatch.setattr("app.rag.shortlist.SCAN", 1)
    assert set(focus(repo, QUESTION).files) == set(repo.files)
