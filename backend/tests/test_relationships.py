"""Evidence correctness and fallback behavior for graph retrieval."""

from types import SimpleNamespace

import pytest

from app.agents.repository_agent import retrieve
from app.rag import relationships as rel
from app.rag.retriever import Retriever
from app.rag.workspace import rank
from app.validation.compare12 import cases

FILES = {
    "src/pay/core.py": """class Root:
    def validate(self):
        return 7
    def submit(self):
        return self.validate()

def charge():
    return "₹"
""",
    "src/pay/__init__.py": "from .core import charge as debit\n",
    "src/pay/tasks.py": """from .core import (
    charge as run,
    Root as Base,
)
class Batch(Base):
    pass
async def process():
    return run()
def shadow(run):
    return run()
def wrong(client):
    return client.charge()
def noise():
    return "charge()"
""",
    "src/pay/jobs.py": "import pay.core as bank\ndef daily():\n    return bank.charge()\n",
    "src/pay/view.py": "from pay import debit\ndef handler():\n    return debit()\n",
    "tests/test_bill.py": "from pay.jobs import daily\ndef test_payment():\n    assert daily()\n",
    "notes.md": "charge()\n",
}


def make(files=None, mode="v14", **kw):
    if files is None:
        files = FILES
    repo = SimpleNamespace(
        commit="a" * 40,
        truncated=False,
        files={p: SimpleNamespace(path=p, size=len(t.encode())) for p, t in files.items()},
        read=files.__getitem__,
    )
    return Retriever(repo, mode=mode, **kw)


@pytest.fixture
def index(monkeypatch):
    monkeypatch.delenv("REPOPILOT_LOCAL_EMBEDDER", raising=False)
    monkeypatch.delenv("REPOPILOT_LOCAL_RERANKER", raising=False)
    return make()


@pytest.mark.parametrize(
    ("q", "expected"),
    [
        ("Who calls charge?", {"pay.tasks.process", "pay.jobs.daily", "pay.view.handler"}),
        ("where is `charge` called?", {"pay.tasks.process", "pay.jobs.daily", "pay.view.handler"}),
        ("What does process call?", {"pay.core.charge"}),
        ("calls from daily", {"pay.core.charge"}),
        ("What does Root.submit call?", {"pay.core.Root.validate"}),
        ("subclasses of Root", {"pay.tasks.Batch"}),
        ("what does Batch inherit from?", {"pay.core.Root"}),
        ("tests for charge", {"tests.test_bill.test_payment"}),
        ("Who imports pay.core?", {"pay.tasks", "pay.jobs", "pay"}),
        ("importers:pay.core.charge", {"pay.tasks", "pay", "pay.view"}),
        ("imports:pay.jobs", {"pay.core"}),
    ],
)
def test_relations(index, q, expected):
    hits = index.search(q, 10)
    assert {h.symbol for h in hits if any(k.startswith("graph_") for k in h.signals)} == expected
    assert all(h.score == pytest.approx(sum(h.signals.values())) for h in hits)
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)
    assert index.relations.last["status"] == "matched"


def test_impact(index):
    index.search("impact of charge")
    paths = index.relations.last["paths"]
    trace = next(p["edges"] for p in paths if p["symbol"] == "tests.test_bill.test_payment")
    assert [edge["to"] for edge in trace] == ["pay.core.charge", "pay.jobs.daily"]
    assert [edge["line"] for edge in trace] == [3, 3]


def test_workspace_support(index):
    result = rank(index, "Which tests cover charge?", "charge", 16000)
    evidence = result["evidence"]
    assert evidence[0]["file_path"] == "tests/test_bill.py"
    assert {"src/pay/core.py", "src/pay/jobs.py"} <= {e["file_path"] for e in evidence}
    assert len({(e["file_path"], e["start_line"]) for e in evidence}) == len(evidence)
    assert [e["id"] for e in evidence] == list(range(1, len(evidence) + 1))
    assert result["retrieval"]["graph"]["intent"] == "tests"


def test_agent(index):
    state = {"issue": "Tests for charge", "plan": {"query": "charge"}}
    assert retrieve(state, index, 16000)["evidence"][0]["file_path"] == "tests/test_bill.py"


def test_plan(index):
    result = rank(index, "trace failure", "callees:process", 16000)
    assert "def charge" in result["evidence"][0]["content"]


@pytest.mark.parametrize("budget", [0, 1, 59, 110, 1024])
def test_utf8(index, budget):
    result = rank(index, "callers:charge", "charge", budget)
    evidence = result["evidence"]
    assert sum(len((e["file_path"] + "\n" + e["content"]).encode()) for e in evidence) <= budget
    assert len(evidence) <= 10


def test_cycle():
    idx = make({"a.py": "def one(): return two()\ndef two(): return one()\n"})
    assert idx.search("impact of one")[0].symbol == "a.two"
    assert len(idx.relations.last["paths"]) == 1


def test_ambiguous():
    files = {**FILES, "other.py": "def charge(): pass\n"}
    idx = make(files)
    q = "Who calls charge?"
    assert idx.search(q) == make(files, "v12").search(q)
    assert idx.relations.last["status"] == "ambiguous"
    assert idx.search("callers:pay.core.charge")[0].symbol.startswith("pay.")


def test_lazy(index):
    assert index.relations.graph is None
    old = make(mode="v12")
    for q in ("Where is charge implemented?", "Root.validate", "read a payment"):
        assert index.search(q) == old.search(q)
        assert rank(index, q, q, 16000)["evidence"] == rank(old, q, q, 16000)["evidence"]
    assert index.relations.graph is None
    index.search("callers:charge")
    graph = index.relations.graph
    index.search("callees:process")
    assert graph is index.relations.graph and not index.relations.sources


def test_bad_source():
    idx = make({**FILES, "bad.py": "def broken(:", "a.py": "raise RuntimeError('do not run')"})
    idx.search("callers:charge")
    assert idx.relations.last["skipped_files"] == 1


def test_local_scope():
    idx = make(
        {
            "a.py": """def target(): pass
def outer():
    def inner(): return target()
    return inner()
def blocked():
    target = print
    target()
"""
        }
    )
    assert idx.search("who calls target")[0].symbol == "a.outer.inner"
    assert len(idx.relations.last["paths"]) == 1


def test_partial():
    idx = make({"m.py": "def main(): helper()\ndef helper(): pass"}, max_chunks=1)
    idx.search("callees:main")
    assert idx.truncated and idx.relations.last["status"] == "unresolved"


def test_long_caller():
    idx = make({"m.py": "def caller():\n" + "    x=1\n" * 80 + "    remote()\ndef remote():pass"})
    hit = idx.search("callers:remote")[0]
    assert hit.chunk.start_line > 1 and "remote()" in hit.chunk.content


def test_visits(index, monkeypatch):
    monkeypatch.setattr(rel, "MAX_VISITS", 1)
    index.search("impact:charge")
    assert index.relations.last["status"] == "limited"


@pytest.mark.parametrize("limit", ["MAX_NODES", "MAX_AST", "MAX_LINKS"])
def test_caps(index, monkeypatch, limit):
    monkeypatch.setattr(rel, limit, 1)
    index.search("callers:charge")
    assert index.relations.last["partial"]


def test_no_graph_route_in_old_suite():
    questions = list(cases())
    assert len(questions) == 110
    assert all(rel.intent(q) is None for *_, q in questions)


def test_default(monkeypatch):
    monkeypatch.delenv("REPOPILOT_RETRIEVAL", raising=False)
    assert make(mode=None).mode == "v10"
    monkeypatch.setenv("REPOPILOT_RETRIEVAL", "v14")
    assert make(mode=None).mode == "v14"
    assert make(mode=None, baseline=True).relations is None
    assert make(mode="v12").relations is None


def test_comprehension_scope():
    idx = make(
        {
            "m.py": "def f(): pass\ndef bad(xs): return [f() for f in xs]\ndef good(xs): return [f() for x in xs]\n"
        }
    )
    assert idx.search("callers:f")[0].symbol == "m.good"
    assert len(idx.relations.last["paths"]) == 1
