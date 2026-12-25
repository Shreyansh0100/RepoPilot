"""Offline retrieval and anti-leakage checks."""

from types import SimpleNamespace

import pytest

from app.agents.repository_agent import retrieve
from app.rag.anchors import AnchorIndex
from app.rag.chunker import CodeChunk
from app.rag.retriever import Retriever
from app.rag.workspace import rank
from app.validation.compare12 import cases
from app.validation.compare14 import PROBES
from app.validation.compare15 import metrics, paired, position, validate
from app.validation.suites15 import DEV, HOLDOUT, PRIOR, PUBLIC, checkout, question_set

SOURCE = """def noisy():
    return 0

def export_table():
    \"\"\"Write records to a compressed archive without overwriting an existing file.\"\"\"
    raise RuntimeError("archive already present")
"""
FILES = {
    "src/tool/store.py": SOURCE,
    "src/tool/run.py": "from .store import export_table\ndef run(): export_table()\n",
    "tests/test_s.py": 'assert "archive already present"\n',
}


def corpus(files):
    return SimpleNamespace(
        files={p: SimpleNamespace(path=p, size=len(s.encode())) for p, s in files.items()},
        commit="a" * 40,
        read=files.__getitem__,
        truncated=False,
    )


@pytest.fixture
def index(monkeypatch):
    monkeypatch.delenv("REPOPILOT_LOCAL_EMBEDDER", raising=False)
    monkeypatch.delenv("REPOPILOT_LOCAL_RERANKER", raising=False)
    return Retriever(corpus(FILES), mode="v15")


@pytest.mark.parametrize(
    "q",
    [
        "src/tool/store.py:6",
        "tool/store.py#L6",
        "Failure at store.py:6:20",
        'File "/app/src/tool/store.py", line 6, in export_table',
        r'File "C:\project\src\tool\store.py", line 6',
        'File "src/tool/store.py", line 1\nFile "src/tool/store.py", line 6',
    ],
)
def test_line(index, q):
    h = index.search(q, 1)[0]
    assert "source_line" in h.signals
    assert h.chunk.start_line <= 6 <= h.chunk.end_line
    assert h.score == pytest.approx(sum(h.signals.values()))
    result = rank(index, q, "noisy", 16000)
    assert result["retrieval"]["anchor"]["line"] == 6
    assert result["evidence"][0]["content"] == h.chunk.content


@pytest.mark.parametrize(
    "q",
    [
        "store.py:0",
        "store.py:100",
        "../store.py:6",
        "other/store.py:6",
        "missing.py:2",
        'What is "archive already present"?',
        'error "too short" "archive already present"',
        'failure "archive already present" and no.py:99',
        "Where is export_table defined?",
    ],
)
def test_abstain(index, q):
    assert index.anchors.locate(q) is None
    assert index.search(q) == Retriever(corpus(FILES), mode="v14").search(q)


def test_duplicate_file(index):
    anchors = AnchorIndex([*index.chunks, CodeChunk("b/tool/store.py", "", 1, 7)])
    assert anchors.locate("store.py:6") is None
    assert anchors.locate("tool/store.py:6") is None
    assert anchors.locate("src/tool/store.py:6").line == 6


def test_quoted(index):
    q = 'RuntimeError: "archive already present"'
    hit = index.search(q, 1)[0]
    assert "diagnostic" in hit.signals
    assert hit.chunk.file_path == "src/tool/store.py"
    result = retrieve({"issue": q, "plan": {"query": "noisy"}}, index, 16000)
    assert result["evidence"][0]["content"] == hit.chunk.content
    assert not AnchorIndex(
        [*index.chunks, CodeChunk("a.py", '"archive already present"', 1, 1)]
    ).locate(q)


def test_context_limit(index):
    result = rank(index, "store.py:6", "store.py:6", 1)
    assert not result["evidence"] and "anchor" not in result["retrieval"]


def test_doc(index):
    text = "Write records to a compressed archive without overwriting an existing file."
    assert "documentation" in index.search(text, 1)[0].signals
    assert index.anchors.locate(text).line == 4
    duplicate = Retriever(corpus({**FILES, "copy.py": SOURCE}), mode="v15")
    assert duplicate.anchors.locate(text) is None


def test_graph_priority(index):
    hit = index.search("Who calls export_table? See store.py:6")[0]
    assert "graph_1hop" in hit.signals
    assert hit.chunk.file_path == "src/tool/run.py"


def test_old_questions(index):
    assert len(list(cases())) == 110
    assert all(index.anchors.locate(q) is None for *_, q in cases())
    assert sum(len(items) for items in PROBES.values()) == 22


def test_switch(monkeypatch):
    monkeypatch.setenv("REPOPILOT_RETRIEVAL", "v15")
    assert Retriever(corpus(FILES)).anchors is not None
    for mode in ("v10", "v11", "v12", "v14"):
        assert Retriever(corpus(FILES), mode=mode).anchors is None
    assert Retriever(corpus(FILES), baseline=True).anchors is None


def test_disjoint():
    groups = [set(DEV), set(HOLDOUT), set(PUBLIC), PRIOR]
    assert sum(map(len, groups)) == len(set.union(*groups))


def test_deterministic_labels():
    a = question_set(corpus(FILES))
    b = question_set(corpus(dict(reversed(list(FILES.items())))))
    assert a == b
    assert {q.group for q in a} == {"identifier", "traceback", "diagnostic", "doc_excerpt"}
    assert all("tests/" not in q.gold[0][0] for q in a)


def test_manual_drift():
    with pytest.raises(ValueError, match="drift"):
        question_set(corpus(FILES), [("src/tool/store.py", "missing", "Example")])


def test_pin(tmp_path):
    folder = tmp_path / "attrs"
    folder.mkdir()
    (folder / "commit.txt").write_text("stale")
    with pytest.raises(ValueError, match="Missing pinned"):
        checkout("attrs", tmp_path)


def row(before, after, group="traceback"):
    def item(k):
        return {"rank": k, "hits": [k], "indexed": True, "ms": 2.5}

    return {"v14": item(before), "v15": item(after), "query": "q", "group": group, "project": "p"}


def test_metrics():
    rows = [row(None, 1), row(2, 2), row(3, None)]
    assert position([("a", 1, 4), ("b", 5, 7)], [("b", 7)]) == 2
    assert position([("a", 1, 4)], [("b", 1)]) is None
    assert metrics(rows, "v15")["mrr10"] == 0.5
    assert paired(rows)["losses"] == paired(rows)["wins"] == paired(rows)["ties"] == 1
    with pytest.raises(ValueError):
        metrics([], "v15")


def test_gate():
    assert not validate([row(None, 1)])
    assert validate([row(3, 3)])
    assert validate([row(None, 1), row(1, 2)])
    assert validate([row(None, 1), row(3, 2, "identifier")])
    assert validate([])
