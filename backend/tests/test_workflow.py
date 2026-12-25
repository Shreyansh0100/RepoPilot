import json
import sys

import pytest

from app.core.exceptions import ExternalServiceError, ValidationError
from app.graph.cli import main
from app.graph.demo import ISSUE, DemoProvider, fixture
from app.graph.state import Finding, Proposal, Review
from app.graph.workflow import run_workflow
from app.repository.index import RepositoryIndex


@pytest.fixture
def repo(tmp_path):
    return RepositoryIndex(fixture(tmp_path))


async def test_repair(repo):
    path = repo.repository / "math_ops.py"
    path.write_text("local changes")
    out = await run_workflow(repo, ISSUE, DemoProvider())
    assert out["commit"] == repo.commit and out["status"] == "proposal_ready"
    assert out["attempts"] == 2 and not out["tests_executed"]
    assert (
        out["trace"]
        == ["planner", "repository", "investigator"] + ["solution", "testing", "reviewer"] * 2
    )
    assert "Remove abs" in out["repair_history"][0]["reason"]
    assert "+    return a + b" in out["diff"]
    assert path.read_text() == "local changes"


async def test_max_repairs(repo):
    class Reject(DemoProvider):
        async def structured(self, system, user, schema):
            if schema is Review:
                return Review(approved=False, feedback="Rejected")
            return await super().structured(system, user, schema)

    out = await run_workflow(repo, ISSUE, Reject(), 3)
    assert out["attempts"] == 4 and out["status"] == "needs_human_review"
    assert not out["review"]["approved"]


async def test_no_hits(repo):
    out = await run_workflow(repo, ISSUE, DemoProvider(), budget=1)
    assert out["status"] == "insufficient_evidence"
    assert out["trace"] == ["planner", "repository"]


async def test_bad_citations(repo):
    class Bad(DemoProvider):
        async def structured(self, system, user, schema):
            if schema is Finding:
                return Finding(supported=True, diagnosis="unknown", citations=[999])
            return await super().structured(system, user, schema)

    out = await run_workflow(repo, ISSUE, Bad())
    assert out["status"] == "insufficient_evidence" and out["attempts"] == 0


@pytest.mark.parametrize(
    "change",
    [
        {"before": "missing"},
        {"after": "return ("},
        {"source_id": 9},
        {"after": "return a - b"},
        {"before": "a"},
    ],
)
async def test_invalid_edit(repo, change):
    class Bad(DemoProvider):
        async def structured(self, system, user, schema):
            result = await super().structured(system, user, schema)
            if schema is Proposal:
                result.edits[0] = result.edits[0].model_copy(update=change)
            return result

    out = await run_workflow(repo, ISSUE, Bad(), 0)
    assert out["status"] == "needs_human_review"
    assert out["feedback"] and out["last"] == "testing" and not out["diff"]


async def test_syntax_feedback_reaches_solution(repo):
    class Repair(DemoProvider):
        async def structured(self, system, user, schema):
            result = await super().structured(system, user, schema)
            if schema is Proposal:
                if self.attempts == 1:
                    result.edits[0].after = "return ("
                else:
                    assert "syntax" in json.loads(user)["feedback"]
            return result

    out = await run_workflow(repo, ISSUE, Repair())
    assert out["status"] == "proposal_ready" and out["trace"].count("reviewer") == 1


async def test_provider_failure(repo):
    class Broken(DemoProvider):
        async def structured(self, *args):
            raise ExternalServiceError("private")

    out = await run_workflow(repo, ISSUE, Broken())
    assert out["status"] == "failed" and "private" not in str(out)


@pytest.mark.parametrize(("issue", "limit"), [("", 2), ("a" * 501, 0), ("test", 4), ("test", -1)])
async def test_bounds(repo, issue, limit):
    with pytest.raises(ValidationError):
        await run_workflow(repo, issue, DemoProvider(), limit)


def test_live_opt_in(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["cli", "--local", ".", "issue"])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
