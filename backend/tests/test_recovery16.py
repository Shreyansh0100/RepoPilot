import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import ExternalServiceError
from app.graph.demo import ISSUE, DemoProvider, fixture
from app.graph.recovery import classify, observe, signature
from app.graph.state import Proposal
from app.graph.state import TestPlan as Regression
from app.graph.workflow import run_workflow
from app.llm.meter import Meter
from app.repository.index import RepositoryIndex
from app.sandbox.docker import DockerRunner, Result
from app.validation.phase16 import Script, evaluate, inspect_index, make_repo
from app.validation.tasks16 import TASKS


@pytest.fixture
def repo(tmp_path):
    return RepositoryIndex(fixture(tmp_path))


def runner(*statuses):
    mock = DockerRunner()
    mock.run = AsyncMock(
        side_effect=[Result(s, "private untrusted pytest output") for s in statuses]
    )
    return mock


@pytest.mark.parametrize("task", TASKS, ids=lambda t: t.name)
@pytest.mark.parametrize("workspace", [False, True])
async def test_flow(tmp_path, task, workspace):
    prefix = {
        "candidate_failed": ["failed", "failed"],
        "weak_regression": ["passed"],
        "suite_failed": ["failed", "passed", "failed"],
    }.get(task.scenario, [])
    end = "failed" if task.scenario == "acceptance_failed" else "passed"
    mock = runner(*prefix, "failed", "passed", "passed", "failed", end)
    row = await evaluate(task, make_repo(task, tmp_path), mock, workspace)
    assert not row["failed_checks"]
    assert bool(row["assessment"].get("acceptance_failed")) == (end == "failed")
    assert "private untrusted" not in json.dumps(row)
    calls = mock.run.call_args_list
    assert calls[-1].args[1] == calls[-2].args[1] == task.acceptance
    assert task.acceptance != task.regression
    assert all(c.args[1] != task.acceptance for c in calls[:-2])


@pytest.mark.parametrize("status", ["timeout", "unavailable", "output_limit", "resource_limit"])
async def test_infrastructure(repo, status):
    mock = runner(status)
    out = await run_workflow(repo, ISSUE, DemoProvider(), runner=mock, recovery=True)
    assert out["status"] == "failed" and mock.run.await_count == 1
    assert out["assessment"]["events"][-1]["next"] == "stop"
    assert out["assessment"]["decisions"] == {"SANDBOX_" + status.upper(): 1}


@pytest.mark.parametrize("n", range(4))
async def test_test_budget(tmp_path, n):
    task = TASKS[3]
    mock = runner(*(["passed"] * (n + 1)))
    out = await run_workflow(
        make_repo(task, tmp_path),
        task.issue,
        Script(task),
        max_repairs=n,
        runner=mock,
        recovery=True,
    )
    assert out["status"] == "needs_human_review"
    assert out["attempts"] == 1 and out["trace"].count("testing") == n + 1
    assert out["assessment"].get("repairs", 0) == n


async def test_shared_budget(repo):
    mock = runner("passed", "failed", "failed")
    out = await run_workflow(repo, ISSUE, DemoProvider(), runner=mock, recovery=True, max_repairs=1)
    assert out["status"] == "needs_human_review" and out["attempts"] == 1
    assert out["assessment"]["decisions"] == {"weak_regression": 1, "candidate_failed": 1}


async def test_invalid_test_then_success(tmp_path):
    task = TASKS[1]

    class Invalid(Script):
        async def structured(self, system, user, schema):
            obj = await super().structured(system, user, schema)
            if schema is Regression:
                if self.calls["TestPlan"] == 1:
                    obj.regression_test = "def broken("
                else:
                    assert json.loads(user)["tests"]["regression_test"] == "def broken("
            return obj

    mock = runner("failed", "passed", "passed")
    out = await run_workflow(
        make_repo(task, tmp_path), task.issue, Invalid(task), runner=mock, recovery=True
    )
    assert out["assessment"]["decisions"] == {"invalid_regression": 1}
    assert out["attempts"] == 1 and out["status"] == "proposal_ready"
    assert out["assessment"]["verdict"] == "regression_passed"


async def test_verified_test_is_kept(repo):
    class Inspect(DemoProvider):
        async def structured(self, system, user, schema):
            if schema is Proposal and self.attempts:
                assert "private untrusted" not in user
                assert "test_add" in json.loads(user)["verified_test"]["regression_test"]
            return await super().structured(system, user, schema)

    mock = runner("failed", "failed", "failed", "passed")
    out = await run_workflow(repo, ISSUE, Inspect(), runner=mock, recovery=True)
    assert out["status"] == "proposal_ready"
    assert len({c.args[1] for c in mock.run.call_args_list}) == 1


async def test_repeated_patch(tmp_path):
    task = TASKS[1]
    mock = runner("failed", "failed")
    out = await run_workflow(
        make_repo(task, tmp_path), task.issue, Script(task), runner=mock, recovery=True
    )
    assert out["status"] == "needs_human_review" and mock.run.await_count == 2
    assert out["assessment"]["decisions"]["repeated_patch"] == 1
    assert "proposal_keys" not in out and "retry_target" not in out


def test_reordered_edits():
    edits = [{"source_id": n, "before": "x", "after": str(n)} for n in [1, 2]]
    assert signature({"edits": edits}) == signature({"edits": edits[::-1], "rationale": "new"})


async def test_meter_and_static(repo):
    p = DemoProvider()
    p.meter = Meter("fixture", 3)
    call = p.meter.start("fixture")
    p.meter.collect(call, {"input_tokens": 13, "output_tokens": 2})
    out = await run_workflow(repo, ISSUE, p, recovery=True)
    assert out["assessment"]["usage"]["input_tokens"] == 13
    assert out["assessment"]["usage"]["estimated_usd"] is None
    assert out["assessment"]["verdict"] == "unexecuted"
    assert out["assessment"]["decisions"] == {"review_rejected": 1}
    assert out["assessment"]["elapsed_ms"] >= 0


async def test_provider_failure(repo):
    class Fails(DemoProvider):
        async def structured(self, *args):
            raise ExternalServiceError()

    out = await run_workflow(repo, ISSUE, Fails(), recovery=True)
    assert out["assessment"]["verdict"] == "blocked" and out["trace"] == ["planner"]


async def test_default_unchanged(repo):
    out = await run_workflow(repo, ISSUE, DemoProvider())
    assert not {"assessment", "retry_target", "proposal_keys"}.intersection(out)


async def test_no_acceptance_result(repo):
    async def empty(result):
        pass

    out = await run_workflow(repo, ISSUE, DemoProvider(), recovery=True, final_check=empty)
    assert out["status"] == "needs_human_review" and out["assessment"]["acceptance_failed"]


async def test_truncated(repo):
    repo.truncated = True
    mock = runner()
    out = await run_workflow(repo, ISSUE, DemoProvider(), recovery=True, runner=mock)
    assert out["trace"] == ["planner", "repository"] and out["status"] == "insufficient_evidence"
    mock.run.assert_not_awaited()


def test_missing_explicit_file(repo):
    update = {"evidence": [{"file_path": "other.py"}]}
    observe({"issue": "Check math_ops.py", "attempts": 0}, update, "repository", 0, 1, repo, False)
    assert update["status"] == "insufficient_evidence"
    assert update["assessment"]["coverage"]["missing_requested"] == 1


async def test_cancellation(repo):
    mock = runner()
    started = asyncio.Event()

    async def blocking(*args):
        started.set()
        await asyncio.Event().wait()

    mock.run.side_effect = blocking
    task = asyncio.create_task(
        run_workflow(repo, ISSUE, DemoProvider(), recovery=True, runner=mock)
    )
    try:
        await asyncio.wait_for(started.wait(), 10)
    finally:
        task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert mock.run.await_count == 1


def test_coverage(repo):
    report = inspect_index(repo.repository)
    assert report["direct"]["python_files_without_chunks"] == 0
    assert report["expanded"]["files_with_chunks"] == 1


@pytest.mark.parametrize(
    ("stage", "kind"),
    [
        ("baseline", "invalid_regression"),
        ("candidate", "candidate_failed"),
        ("suite", "suite_failed"),
    ],
)
def test_test_error(stage, kind):
    assert (
        classify("testing", {"execution": {stage: "test_error"}, "feedback": "review approved"})[0]
        == kind
    )


def test_static_failure():
    assert classify("testing", {"feedback": "wrong edit"}) == ("invalid_patch", "solution")
