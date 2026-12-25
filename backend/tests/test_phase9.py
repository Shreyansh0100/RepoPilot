import asyncio
import json
import subprocess
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.llm.policy import ModelDisabled, enabled
from app.llm.providers.openai import OpenAIProvider
from app.rag.embeddings import OpenAIEncoder
from app.sandbox.docker import Result
from app.studio import runtime, server
from app.validation import replay


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("REPOPILOT_ALLOW_PAID", "0")
    with TestClient(
        server.create_studio(tmp_path, "secret"), headers={"Authorization": "Bearer secret"}
    ) as browser:
        yield browser


@pytest.mark.parametrize("value", [None, "true", "0", "yes", " 1"])
def test_gate(value, monkeypatch):
    if value is None:
        monkeypatch.delenv("REPOPILOT_ALLOW_PAID", raising=False)
    else:
        monkeypatch.setenv("REPOPILOT_ALLOW_PAID", value)
    cfg = Settings(_env_file=None, openai_api_key=SecretStr("saved"))
    for constructor in (OpenAIProvider, OpenAIEncoder):
        with pytest.raises(ModelDisabled):
            constructor(cfg)
    monkeypatch.setenv("REPOPILOT_ALLOW_PAID", "1")
    assert enabled(cfg)
    assert not enabled(Settings(_env_file=None, openai_api_key=SecretStr(" ")))


@pytest.mark.parametrize(
    "payload",
    [
        {"repairs": True},
        {"sandbox": "false"},
        {"extra": "private-value"},
        {"issue": "private-value\x00"},
    ],
)
def test_invalid(client, payload):
    r = client.post("/studio-api/run", json=payload)
    assert r.status_code == 422 and "private-value" not in r.text


def test_body(client):
    assert client.post("/studio-api/run", json={"issue": "x" * 17000}).status_code == 413
    assert client.post("/studio-api/run", content="hello").status_code == 415


async def test_chunked():
    messages = iter(
        [
            {"type": "http.request", "body": b"a" * 10000, "more_body": True},
            {"type": "http.request", "body": b"b" * 7000},
        ]
    )

    async def receive():
        return next(messages)

    send = AsyncMock()
    target = AsyncMock()
    await runtime.BodyLimit(target)(
        {"type": "http", "method": "POST", "headers": [(b"content-type", b"application/json")]},
        receive,
        send,
    )
    assert send.await_args_list[0].args[0]["status"] == 413
    target.assert_not_awaited()


def test_disabled_even_with_consent(client):
    r = client.post(
        "/studio-api/run",
        json={"source": "github", "issue": "test", "consent": True, "url": replay.CASE.repo},
    )
    assert r.status_code == 400


def test_summary(client):
    url = "/studio-api/metrics"
    assert client.get(url, headers={"Authorization": "wrong"}).status_code == 401
    response = client.post("/studio-api/run", json={"issue": "private-value"})
    trace = response.headers["x-trace-id"]
    events = [json.loads(s[6:]) for s in response.text.splitlines() if s.startswith("data: ")]
    assert all(event["trace_id"] == trace for event in events)
    data = client.get(url).json()
    assert not data["active"] and data["counts"]["proposal_ready"] == 1
    assert data["recent"][0]["trace_id"] == trace
    assert [s["agent"] for s in data["recent"][0]["steps"]] == events[-1]["result"]["trace"]
    assert not any(
        value in json.dumps(data)
        for value in ["private-value", "secret", "sessions.py", "expires_at"]
    )


def test_limits(client):
    state = client.app.state.runtime
    state.busy = True
    assert client.post("/studio-api/run", json={}).status_code == 409
    state.busy = False
    state.starts.extend([runtime.monotonic()] * 12)
    r = client.post("/studio-api/run", json={})
    assert r.status_code == 429 and r.headers["retry-after"] == "60"


def test_timeout(client, monkeypatch):
    async def slow(*args):
        await asyncio.sleep(5)

    monkeypatch.setattr(server, "execute", slow)
    monkeypatch.setattr(runtime, "RUN_TIMEOUT", 0.01)
    assert "timed out" in client.post("/studio-api/run", json={}).text
    assert client.get("/studio-api/metrics").json()["counts"]["timeout"] == 1
    assert not client.app.state.runtime.busy


def test_error_sanitized(client, monkeypatch):
    async def bad(*args):
        raise RuntimeError("hidden-message")

    monkeypatch.setattr(server, "execute", bad)
    r = client.post("/studio-api/run", json={})
    assert "Workflow stopped" in r.text and "hidden-message" not in r.text
    assert not client.app.state.runtime.busy


async def test_replay(tmp_path, monkeypatch):
    target = tmp_path / replay.CASE.target
    target.parent.mkdir(parents=True)
    target.write_text(replay.BEFORE + "\n")
    for args in [
        ["init", "-q"],
        ["add", "."],
        ["-c", "user.name=test", "-c", "user.email=test@example.com", "commit", "-qm", "fixture"],
    ]:
        await asyncio.to_thread(subprocess.run, ["git", *args], cwd=tmp_path, check=True)
    runner = AsyncMock()
    with pytest.raises(ValueError, match="changed"):
        await replay.verify(tmp_path, runner)
    runner.run.assert_not_called()
    from app.repository.index import RepositoryIndex

    source = RepositoryIndex(tmp_path)
    monkeypatch.setattr(
        replay, "REVIEWED", {replay.CASE.target: source.files[replay.CASE.target].oid}
    )
    # Include a test file in the reviewed set to exercise the suite path.
    (tmp_path / "test_sample.py").write_text("def test_sample(): pass")
    for args in [
        ["add", "."],
        ["-c", "user.name=test", "-c", "user.email=test@example.com", "commit", "-qm", "suite"],
    ]:
        await asyncio.to_thread(subprocess.run, ["git", *args], cwd=tmp_path, check=True)
    replay.REVIEWED["test_sample.py"] = RepositoryIndex(tmp_path).files["test_sample.py"].oid
    runner.run.side_effect = [Result(x) for x in ["failed", "passed", "passed", "failed", "passed"]]
    data = await replay.verify(tmp_path, runner)
    assert data["model_calls"] == 0 and data["acceptance"]["candidate"] == "passed"
    assert runner.run.await_count == 5


async def test_cancel_releases_slot(tmp_path):
    state = runtime.Runtime()
    started = asyncio.Event()
    stopped = asyncio.Event()

    async def long_job(job, local, push):
        started.set()
        try:
            await asyncio.sleep(30)
        finally:
            stopped.set()

    response = state.response(server.Job(), long_job, tmp_path)
    scope = {"type": "http", "asgi": {"spec_version": "2.4"}}
    stream = asyncio.create_task(response(scope, AsyncMock(), AsyncMock()))
    await asyncio.wait_for(started.wait(), 2)
    stream.cancel()
    with pytest.raises(asyncio.CancelledError):
        await stream
    assert stopped.is_set() and not state.busy
    assert state.counts["cancelled"] == 1


def test_metrics_bounded(client, monkeypatch):
    async def fast(job, local, push):
        push({"type": "done", "result": {"status": "proposal_ready"}})

    monkeypatch.setattr(server, "execute", fast)
    for _ in range(21):
        client.app.state.runtime.starts.clear()
        assert client.post("/studio-api/run", json={}).status_code == 200
    summary = client.get("/studio-api/metrics").json()
    assert len(summary["recent"]) == 20 and summary["counts"]["started"] == 21
