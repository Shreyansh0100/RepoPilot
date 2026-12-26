import json
from types import SimpleNamespace

import pytest

from app.investigation.actions import Action
from app.investigation.intent import IntentIndex, interleave
from app.investigation.loop import investigate, missing_definitions
from app.investigation.tools import Toolkit
from app.rag.chunker import CodeChunk
from app.sandbox.docker import Result
from app.validation.phase16 import evaluate, make_repo
from app.validation.phase21 import HERE, gate, git_suite, paired, rank, stats, suite, summarize
from app.validation.repair21 import Guided
from app.validation.tasks16 import TASKS


def test_lock():
    _, rows, lock = suite()
    assert len(rows) == 32 and lock == json.loads((HERE / "freeze21.json").read_text())


def test_denominators():
    rows = [{"v20": None, "v21": 5}, {"v20": 3, "v21": 6}, {"v20": None, "v21": None}]
    s = summarize(rows)
    assert s["wins@5"] == s["losses@5"] == 1 and s["paired_sign_p"] == 1
    assert stats(rows, "v20")["n"] == 3
    assert not gate({"overall": s}, {"minimum_delta": 1, "max_top1_loss": 0})


def test_rank_path_and_interval():
    hits = [CodeChunk("b.py", "", 2, 9), CodeChunk("a.py", "", 1, 3)]
    assert rank(hits, "a.py", 3) == 2 and rank(hits, "a.py", 4) is None
    assert len(interleave(hits, hits)) == 2


def test_documentation_and_syntax_error():
    idx = IntentIndex(
        {
            "p.py": "def alpha():\n    '''Purchase order reconciliation'''\n    return 0\n",
            "bad.py": "def a(:",
        }
    )
    assert idx.partial and idx.search("reconciliation")[0].start_line == 1
    assert idx.search("xyzzy") == []


def test_new_path(tmp_path, monkeypatch):
    repo = make_repo(TASKS[0], tmp_path)
    monkeypatch.setattr(Toolkit, "remote", lambda *_: ([], "offline"))
    action = Action(tool="search", argument="count partial pages", check="test")
    assert Toolkit(repo, "pages").execute(action)[1] == "intent/offline"
    assert Toolkit(repo, "pages", optimized=False).execute(action)[1] == "lexical/offline"


def test_git(tmp_path):
    repo = make_repo(TASKS[0], tmp_path)
    p = tmp_path / "blind.json"
    data = {
        "checkout": str(repo.repository),
        "commit": repo.commit,
        "questions": [["count partial pages", "pages.py", "page_count"]],
    }
    p.write_text(json.dumps(data))
    repos, rows, _ = git_suite(p)
    assert paired(repos, rows)["packages"]["git"]["v21"]["hits@5"] == 1
    data["commit"] = "0" * 40
    p.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        git_suite(p)


def test_ambiguous_names():
    items = [
        {"id": i, "file_path": str(i), "start_line": 1, "content": "def add_record(): pass"}
        for i in (1, 2)
    ]
    a = Action(
        tool="finish", check="x", argument="Use add_record", citations=[3], quotes=["add_record()"]
    )
    assert missing_definitions(a, items) == []
    assert missing_definitions(a, items[:1]) == [1]


@pytest.mark.parametrize("correct", [True, False])
async def test_citation_repair(tmp_path, correct):
    fixture = SimpleNamespace(
        name="proof",
        files={
            "a.py": "def store_entry():\n    return 1\n",
            "b.py": "from a import store_entry\nstore_entry()\n",
        },
    )
    repo = make_repo(fixture, tmp_path)

    class Model:
        async def structured(self, system, user, schema):
            payload = json.loads(user)
            if len(payload["evidence"]) < 2:
                return Action(
                    tool="read", argument="b.py" if payload["evidence"] else "a.py", check="source"
                )
            ids = payload.get("required_definition_ids")
            if ids:
                assert ids == [1]
            extra = bool(ids and correct)
            return Action(
                tool="finish",
                argument="Invokes store_entry",
                check="diagnosis",
                citations=[2, 1] if extra else [2],
                quotes=["store_entry()", "def store_entry("] if extra else ["store_entry()"],
            )

    r = await investigate(repo, {"issue": "where", "plan": {"query": "store"}}, Model(), 8000)
    assert r["investigation"]["decisions"] == 4
    if correct:
        assert r["finding"]["citations"] == [2, 1]
    else:
        assert r["status"] == "needs_human_review" and "finding" not in r


@pytest.mark.parametrize("task", TASKS, ids=lambda t: t.name)
async def test_iterative_controls(task, tmp_path):
    # Simulate sandbox verdicts here. repair21 runs the same cases with Docker.
    class Simulated:
        async def run(self, files, test):
            if test == task.first and task.scenario == "weak_regression":
                return Result("passed")
            if files == task.files:
                return Result("failed")
            if test == task.acceptance and task.scenario == "acceptance_failed":
                return Result("failed")
            if (
                task.first
                and task.scenario in ("candidate_failed", "suite_failed")
                and (
                    any(
                        files[p] == task.files[p].replace(old, task.first)
                        for p, old, _ in task.edits
                    )
                    and (test is None or task.scenario == "candidate_failed")
                )
            ):
                return Result("failed")
            return Result("passed")

    report = await evaluate(
        task, make_repo(task, tmp_path), Simulated(), False, guided=Guided(task)
    )
    assert not report["failed_checks"], report
