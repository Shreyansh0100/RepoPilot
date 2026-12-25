"""Regression for a valid implementation bundled with edits to repository tests."""

import json
import subprocess
from unittest.mock import AsyncMock

import pytest

from app.graph.demo import ISSUE, DemoProvider, fixture
from app.graph.state import Finding, Proposal
from app.graph.workflow import run_workflow
from app.repository.index import RepositoryIndex
from app.sandbox.docker import DockerRunner, Result
from app.sandbox.execution import editable_source

ORIGINAL = "from math_ops import add\n\ndef test_add():\n    assert add(4, 0) == 4\n"


class Mixed(DemoProvider):
    def __init__(self):
        super().__init__()
        self.stages = []
        self.ids = {}

    async def structured(self, system, user, schema):
        self.stages.append(schema.__name__)
        payload = json.loads(user)
        if schema is Finding:
            self.ids = {e["file_path"]: e["id"] for e in payload["evidence"]}
            return Finding(
                supported=True, diagnosis="Wrong operator", citations=list(self.ids.values())
            )
        if schema is Proposal:
            self.attempts += 1
            assert [e["file_path"] for e in payload["evidence"]] == ["math_ops.py"]
            edits = [{"source_id": self.ids["math_ops.py"], "before": "a - b", "after": "a + b"}]
            if self.attempts == 1:
                edits.append(
                    {
                        "source_id": self.ids["tests/test_math.py"],
                        "before": "assert add(4, 0) == 4",
                        "after": "assert add(3, 1) == 4",
                    }
                )
            else:
                assert "Allowed source IDs" in payload["feedback"]
            return Proposal(rationale="Fix addition", edits=edits)
        return await super().structured(system, user, schema)


@pytest.fixture
def repo_with_tests(tmp_path):
    root = fixture(tmp_path)
    (root / "tests").mkdir()
    (root / "tests/test_math.py").write_text(ORIGINAL)
    for args in (["add", "tests/test_math.py"], ["commit", "-m", "test"]):
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "core.hooksPath=/dev/null",
                *args,
            ],
            cwd=root,
            check=True,
        )
    return RepositoryIndex(root)


@pytest.mark.parametrize("budget", [0, 1])
async def test_mixed_proposal(repo_with_tests, budget):
    provider = Mixed()
    runner = DockerRunner()
    runner.run = AsyncMock(side_effect=[Result(s) for s in ["failed", "passed", "passed"]])
    out = await run_workflow(repo_with_tests, ISSUE, provider, budget, runner=runner)
    assert out["repair_history"][0]["agent"] == "testing"
    if not budget:
        assert out["status"] == "needs_human_review"
        assert "TestPlan" not in provider.stages
        runner.run.assert_not_called()
        return
    assert provider.stages == ["Plan", "Finding", "Proposal", "Proposal", "TestPlan", "Review"]
    assert out["status"] == "proposal_ready" and "test_math.py" not in out["diff"]
    assert runner.run.await_count == 3
    assert all(c.args[0]["tests/test_math.py"] == ORIGINAL for c in runner.run.await_args_list)


@pytest.mark.parametrize(
    "path",
    ["tests/test_simple.py", "tests/helpers.py", "pkg/conftest.py", "abc_test.py", "file.txt"],
)
def test_disallowed(path):
    assert not editable_source(path)
