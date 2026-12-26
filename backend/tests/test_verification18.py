from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.graph.demo import ISSUE, DemoProvider, fixture
from app.graph.workflow import run_workflow
from app.repository.index import RepositoryIndex


@pytest.mark.parametrize("recovery", [False, True])
@pytest.mark.parametrize(
    "answer",
    [
        None,
        {},
        {"candidate": "passed"},
        {"scope": "unexpected_files"},
        {"baseline": "passed", "candidate": "passed"},
        {"baseline": "failed", "candidate": "failed"},
    ],
)
async def test_fail_closed(tmp_path, answer, recovery):
    store = Mock()
    store.recall.return_value = []
    store.begin.return_value = uuid4()

    async def check(result):
        if answer is not None:
            result["acceptance"] = answer

    out = await run_workflow(
        RepositoryIndex(fixture(tmp_path)),
        ISSUE,
        DemoProvider(),
        store=store,
        scope="test",
        recovery=recovery,
        final_check=check,
    )
    assert out["status"] == "needs_human_review"
    assert store.finish.call_args.args[1]["status"] == "needs_human_review"


@pytest.mark.parametrize("recovery", [False, True])
async def test_static_label(tmp_path, recovery):
    out = await run_workflow(
        RepositoryIndex(fixture(tmp_path)), ISSUE, DemoProvider(), recovery=recovery
    )
    assert out["status"] == "proposal_ready" and out["verification"] == "unexecuted"


def test_memory_ignores_failed_acceptance():
    from app.graph.verification import verdict
    from app.memory.store import lesson_paths

    state = {
        "status": "proposal_ready",
        "tests_executed": True,
        "review": {"approved": True},
        "execution": {"baseline": "failed", "candidate": "passed"},
        "proposal": {"edits": [{"source_id": 1}]},
        "evidence": [{"file_path": "x.py", "id": 1}],
    }
    assert verdict(state) == "regression_passed" and lesson_paths(state) == ["x.py"]
    state["acceptance"] = {"baseline": "passed", "candidate": "passed"}
    assert verdict(state) == "blocked" and not lesson_paths(state)
    state["acceptance"]["baseline"] = "failed"
    assert verdict(state) == "acceptance_passed"
    state["execution"]["suite"] = "failed"
    assert verdict(state) == "blocked" and not lesson_paths(state)


def test_missing_ranks_count_as_misses():
    from app.validation.generalization import summarize

    rows = [{"v10": None, "v15": 2, "v10_indexed": False, "v15_indexed": True}]
    assert summarize(rows)["v10"]["mrr10"] == 0
    assert summarize(rows)["v15"]["mrr10"] == 0.5


@pytest.mark.parametrize("recovery", [False, True])
async def test_independent_success(tmp_path, recovery):
    from unittest.mock import AsyncMock

    from app.sandbox.docker import DockerRunner, Result

    async def check(result):
        result["acceptance"] = {"baseline": "failed", "candidate": "passed"}

    runner = DockerRunner()
    runner.run = AsyncMock(side_effect=[Result(s, "") for s in ["failed", "passed"] * 2])
    out = await run_workflow(
        RepositoryIndex(fixture(tmp_path)),
        ISSUE,
        DemoProvider(),
        runner=runner,
        recovery=recovery,
        final_check=check,
    )
    assert out["status"] == "proposal_ready"
    assert out["verification"] == "acceptance_passed"
