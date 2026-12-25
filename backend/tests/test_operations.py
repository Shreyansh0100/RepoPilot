"""Failure injection and concurrency checks. Never access a live model."""

import asyncio
import json
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.requests import ClientDisconnect

from app.llm.meter import LiveError, Meter
from app.studio import operations, runtime, server
from app.studio.operations import Circuit, Guarded, Operations


@pytest.fixture
def client(tmp_path):
    with TestClient(
        server.create_studio(tmp_path, "key"), headers={"authorization": "Bearer key"}
    ) as browser:
        yield browser


@pytest.mark.parametrize("suffix", ["live", "ready", "metrics"])
def test_private(client, suffix):
    assert client.get("/studio-api/" + suffix, headers={"authorization": ""}).status_code == 401


def test_idempotent_admission(client):
    url = "/studio-api/run"
    headers = {"Idempotency-Key": "private-key-999"}
    assert client.post(url, json={}, headers=headers).status_code == 200
    assert client.post(url, json={}, headers=headers).status_code == 409
    assert client.post(url, json={}, headers={"Idempotency-Key": "!"}).status_code == 400
    data = client.get("/studio-api/metrics").json()
    assert data["counts"]["duplicate"] == data["counts"]["started"] == 1
    assert "private-key" not in json.dumps(data)
    assert data["operations"]["agent_p95_ms"]["planner"] >= 0
    assert data["operations"]["workflow_ms"]["samples"] == 1


def test_key_expiry(monkeypatch):
    now = [1]
    monkeypatch.setattr(runtime, "monotonic", lambda: now[0])
    state = runtime.Runtime()
    state.admit("abcdefgh")
    with pytest.raises(HTTPException):
        state.admit("ijklmnop")
    state.busy = False
    state.admit("ijklmnop")
    now[0] += 600
    state.busy = False
    state.admit("abcdefgh")
    assert len(state.keys) == 1


async def test_provider_recovery():
    now = [10]
    circuit = Circuit(lambda: now[0])
    call = AsyncMock(side_effect=LiveError("CONNECTION", "transient"))
    for _ in range(3):
        with pytest.raises(LiveError, match="CONNECTION"):
            await circuit.invoke(call, 1)
    with pytest.raises(LiveError, match="CIRCUIT_OPEN"):
        await circuit.invoke(call, 1)
    assert call.await_count == 3 and circuit.snapshot()["retry_after_s"] == 60
    now[0] += 60
    entered, release = asyncio.Event(), asyncio.Event()

    async def probe():
        entered.set()
        await release.wait()
        return 42

    task = asyncio.create_task(circuit.invoke(probe, 2))
    await asyncio.wait_for(entered.wait(), 1)
    with pytest.raises(LiveError, match="CIRCUIT_OPEN"):
        await circuit.invoke(call, 1)
    release.set()
    assert await task == 42 and circuit.snapshot()["state"] == "closed"


@pytest.mark.parametrize("code", ["AUTH", "QUOTA", "SCHEMA", "CALL_LIMIT"])
async def test_non_service_failure(code):
    circuit = Circuit()
    with pytest.raises(LiveError):
        await circuit.invoke(AsyncMock(side_effect=LiveError(code, "x")), 1)
    assert circuit.failures == 0


async def test_stage_timeout():
    circuit = Circuit()
    with pytest.raises(LiveError, match="STAGE_TIMEOUT"):
        await circuit.invoke(lambda: asyncio.sleep(10), 0.01)
    assert circuit.failures == 1


async def test_usage_and_token_threshold(monkeypatch):
    monkeypatch.setenv("RP13_STOP_AFTER_TOKENS", "7")
    meter = Meter("fake", 10)

    async def call(*args):
        row = meter.start("Plan")
        meter.collect(row, {"input_tokens": 6, "output_tokens": 2})
        return "ok"

    ops = Operations()
    provider = Guarded(SimpleNamespace(meter=meter, structured=call), "openai", ops)
    assert await provider.structured("s", "private", None) == "ok"
    with pytest.raises(LiveError, match="TOKEN_LIMIT"):
        await provider.structured("s", "private", None)
    assert ops.usage["attempts"] == 1 and ops.usage["input_tokens"] == 6
    assert "private" not in json.dumps(ops.snapshot())


def test_missing_usage():
    meter = Meter("fake", 5)
    meter.stop_after_tokens = 5
    meter.start("Plan")
    with pytest.raises(LiveError, match="USAGE_UNKNOWN"):
        meter.start("Plan")


@pytest.mark.parametrize("value", ["-1", "301", "abc", "0"])
def test_invalid_deadline(value, monkeypatch):
    monkeypatch.setenv("RP13_PROVIDER_SECONDS", value)
    with pytest.raises(ValueError):
        Operations()


def test_probe_failure_redacted(client, monkeypatch):
    monkeypatch.setattr(operations, "probe_storage", Mock(side_effect=RuntimeError("private")))
    r = client.get("/studio-api/ready")
    assert r.status_code == 503 and "private" not in r.text
    assert client.get("/studio-api/live").status_code == 200


async def test_probe_coalescing(monkeypatch):
    probe = Mock(return_value={"status": "degraded"})
    monkeypatch.setattr(operations, "probe_storage", probe)
    ops = Operations()
    replies = await asyncio.gather(*(ops.readiness() for _ in range(24)))
    assert all(row["status"] == "degraded" for row in replies)
    assert await ops.readiness() == replies[0]
    probe.assert_called_once()


@pytest.mark.parametrize(("schema", "expected"), [(1, "degraded"), (2, "not_ready")])
def test_storage_config(monkeypatch, schema, expected):
    monkeypatch.setattr(operations, "MemoryConfig", lambda: SimpleNamespace(database_url=True))
    store = Mock()
    store.health.return_value = {"schema": schema, "postgres": "ready", "redis": "degraded"}
    monkeypatch.setattr(operations, "Store", lambda config: store)
    assert operations.probe_storage()["status"] == expected
    store.cache.close.assert_called_once()


@pytest.mark.skipif(
    os.getenv("REPOPILOT_STORAGE_TEST") != "1", reason="requires disposable storage"
)
def test_disposable_ready(client):
    assert client.get("/studio-api/ready").json()["status"] == "ready"


async def test_concurrent_burst(tmp_path, monkeypatch):
    entered, release = asyncio.Event(), asyncio.Event()

    async def slow(job, local, send):
        entered.set()
        await release.wait()
        send({"type": "done", "result": {"status": "proposal_ready"}})

    monkeypatch.setattr(server, "execute", slow)
    app = server.create_studio(tmp_path, "k")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        headers={"authorization": "Bearer k"},
    ) as api:
        first = asyncio.create_task(api.post("/studio-api/run", json={}))
        await asyncio.wait_for(entered.wait(), 2)
        others = await asyncio.gather(*(api.post("/studio-api/run", json={}) for _ in range(32)))
        assert all(r.status_code == 409 for r in others)
        assert (await api.get("/studio-api/live")).status_code == 200
        release.set()
        assert (await first).status_code == 200
        assert app.state.runtime.counts["started"] == 1 and not app.state.runtime.busy


def test_overflow(client, monkeypatch):
    async def flood(job, local, send):
        for _ in range(100):
            send({"type": "start", "agent": "planner"})

    monkeypatch.setattr(server, "execute", flood)
    reply = client.post("/studio-api/run", json={})
    assert "Stream event limit" in reply.text
    assert not client.app.state.runtime.busy


async def test_slow_send(tmp_path, monkeypatch):
    state = runtime.Runtime()
    monkeypatch.setattr(runtime, "SEND_TIMEOUT", 0.01)

    async def stuck(message):
        await asyncio.sleep(2)

    response = state.response(server.Job(), AsyncMock(), tmp_path)
    with pytest.raises(ClientDisconnect):
        await response({"type": "http", "asgi": {"spec_version": "2.4"}}, AsyncMock(), stuck)
    assert not state.busy and state.counts["slow_send"] == 1


def test_window():
    ops = Operations()
    for n in range(200):
        ops.record({"ms": n, "steps": []})
    assert ops.snapshot()["workflow_ms"] == {"samples": 100, "p50": 149, "p95": 194, "p99": 198}


def test_live_path_with_scripted_outage(tmp_path, monkeypatch):
    repo = server.fixture(tmp_path)
    calls = AsyncMock(side_effect=LiveError("CONNECTION", "Temporary failure"))

    def fake(*args):
        return SimpleNamespace(meter=Meter("mock", 5), structured=calls)

    monkeypatch.setattr(server, "enabled", lambda cfg: True)
    monkeypatch.setattr(server, "create_provider", fake)
    with TestClient(
        server.create_studio(repo, "key"), headers={"authorization": "Bearer key"}
    ) as api:
        job = {"source": "local", "provider": "openai", "issue": "private-text", "consent": True}
        for _ in range(3):
            assert "CONNECTION" in api.post("/studio-api/run", json=job).text
        assert "CIRCUIT_OPEN" in api.post("/studio-api/run", json=job).text
        assert calls.await_count == 3
        assert "proposal_ready" in api.post("/studio-api/run", json={}).text
        metrics = api.get("/studio-api/metrics")
        assert "private-text" not in metrics.text
        assert metrics.json()["operations"]["providers"]["openai"]["state"] == "open"


async def test_cancelled_half_open_probe():
    clock = [100]
    circuit = Circuit(lambda: clock[0])
    circuit.until = 99
    with pytest.raises(asyncio.CancelledError):
        await circuit.invoke(AsyncMock(side_effect=asyncio.CancelledError), 1)
    assert not circuit.probing
    assert await circuit.invoke(AsyncMock(return_value=True), 1)
