import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app.graph.demo import ISSUE, DemoProvider, fixture
from app.graph.workflow import run_workflow
from app.repository.index import RepositoryIndex
from app.sandbox.docker import DockerRunner, Result, command, exchange
from app.sandbox.execution import snapshot, validate


@pytest.fixture
def repo(tmp_path):
    return RepositoryIndex(fixture(tmp_path))


def fake(*outcomes):
    runner = DockerRunner()
    runner.run = AsyncMock(side_effect=[Result(status, "assert 3 == -3") for status in outcomes])
    return runner


async def test_failed_candidate_repaired(repo):
    runner = fake("failed", "failed", "failed", "passed")
    (repo.repository / "math_ops.py").write_text("private working tree edit")
    out = await run_workflow(repo, ISSUE, DemoProvider(), runner=runner)
    assert out["status"] == "proposal_ready" and out["attempts"] == 2
    assert out["tests_executed"] and out["execution"] == {
        "baseline": "failed",
        "candidate": "passed",
    }
    assert out["repair_history"][0]["agent"] == "testing"
    assert out["trace"].count("reviewer") == 1
    calls = runner.run.call_args_list
    assert len({call.args[1] for call in calls}) == 1
    assert "return a - b" in calls[0].args[0]["math_ops.py"]
    assert "return abs" in calls[1].args[0]["math_ops.py"]
    assert "return a + b" in calls[3].args[0]["math_ops.py"]
    assert (repo.repository / "math_ops.py").read_text() == "private working tree edit"


@pytest.mark.parametrize("failure", ["timeout", "output_limit", "unavailable", "resource_limit"])
async def test_infrastructure_stops(repo, failure):
    out = await run_workflow(repo, ISSUE, DemoProvider(), runner=fake(failure))
    assert out["status"] == "failed" and not out["tests_executed"]
    assert out["error"] == "SANDBOX_" + failure.upper()
    assert out["last"] == "testing"


@pytest.mark.parametrize("baseline", ["passed", "test_error"])
async def test_weak_baseline(repo, baseline):
    out = await run_workflow(repo, ISSUE, DemoProvider(), max_repairs=0, runner=fake(baseline))
    assert out["status"] == "needs_human_review" and not out["review"]


async def test_suite(repo, monkeypatch):
    monkeypatch.setattr(
        "app.sandbox.execution.snapshot",
        lambda _: {"a.py": "x=0", "test_a.py": "def test_x(): pass"},
    )
    runner = fake("failed", "passed", "failed")
    out = await validate(repo, {"a.py": "x=1"}, "assert True", runner)
    assert out["feedback"].startswith("suite failed")
    assert runner.run.call_args.args[1] is None


async def test_invalid_changes(repo):
    runner = fake()
    for name in ["../bad.py", "test_math.py", "README.md"]:
        result = await validate(repo, {name: "bad"}, "assert True", runner)
        assert result["status"] == "failed"
    assert "feedback" in await validate(repo, {"math_ops.py": "ok"}, "def broken(", runner)
    runner.run.assert_not_called()


def test_snapshot_restrictions(repo):
    repo.truncated = True
    with pytest.raises(ValueError):
        snapshot(repo)
    repo.truncated = False
    repo.files["math_ops.py"].path = "../math_ops.py"
    with pytest.raises(ValueError):
        snapshot(repo)


def test_docker_flags():
    args = command("unique")
    assert {
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--user=65534:65534",
        "--memory=256m",
        "--security-opt=no-new-privileges",
        "--pids-limit=64",
        "--pull=never",
        "--rm",
    } <= set(args)
    assert not {"--privileged", "-v", "--mount", "--env", "-e"} & set(args)


async def test_missing_docker(monkeypatch):
    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(side_effect=FileNotFoundError))
    assert (await DockerRunner().run({}, None)).status == "unavailable"


async def test_output_cap():
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        "import sys;sys.stdin.read();print('x'*70000)",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
    )
    assert (await exchange(proc, b"{}")).status == "output_limit"
    await proc.communicate()


async def test_timeout_cleanup(monkeypatch):
    cleanup = AsyncMock()
    monkeypatch.setattr("app.sandbox.docker.remove", cleanup)
    monkeypatch.setattr("app.sandbox.docker.exchange", AsyncMock(side_effect=TimeoutError))
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        "import time;time.sleep(30)",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
    )
    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=proc))
    result = await DockerRunner().run({}, None)
    assert result.status == "timeout" and proc.returncode is not None
    cleanup.assert_awaited_once()


@pytest.mark.parametrize(
    ("code", "test", "expected"),
    [
        ("a - b", "def test_add(): assert add(-4,1)==-3", 10),
        ("abs(a + b)", "def test_add(): assert add(-4,1)==-3", 10),
        ("a + b", "def test_add(): assert add(-4,1)==-3", 0),
        ("a + b", "def helper(): pass", 11),
        ("a + b", "def test_add(): assert add(1,2)==3", 0),
    ],
)
def test_worker_trusted_constants_only(tmp_path, code, test, expected):
    # Exercise the image entry point only on this fixed, hand-written fixture.
    worker = Path(__file__).resolve().parents[1] / "sandbox_image" / "worker.py"
    files = {"math_ops.py": "def add(a,b): return " + code}
    regression = "from math_ops import add\n" + test
    if "1,2" in test:
        files["test_ops.py"] = regression
        regression = None
    out = subprocess.run(
        [sys.executable, "-I", "-B", str(worker)],
        check=False,
        input=json.dumps({"files": files, "test": regression}),
        cwd=tmp_path,
        env={"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "PATH": os.defpath},
        text=True,
        capture_output=True,
        timeout=15,
    )
    assert out.returncode == expected, out.stdout + out.stderr


@pytest.mark.skipif(
    os.getenv("REPOPILOT_DOCKER_TEST") != "1", reason="Requires local sandbox image"
)
async def test_real_docker(repo):
    out = await run_workflow(repo, ISSUE, DemoProvider(), runner=DockerRunner())
    assert out["status"] == "proposal_ready", out
    assert out["tests_executed"] and out["attempts"] == 2
    assert out["execution"] == {"baseline": "failed", "candidate": "passed"}
    assert out["repair_history"][0]["agent"] == "testing"
