import json
import os
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.exceptions import ResourceNotFound
from app.graph.demo import ISSUE, DemoProvider, fixture
from app.graph.workflow import run_workflow
from app.main import create_app
from app.memory import config
from app.memory.config import MemoryConfig
from app.memory.store import StorageError, Store, lesson_paths, scope_for, terms
from app.repository.index import RepositoryIndex
from app.sandbox.docker import DockerRunner, Result


def test_init_handles_existing_config(tmp_path, monkeypatch):
    path = tmp_path / ".env.phase7"
    monkeypatch.setattr(config, "ENV", path)
    assert config.initialize()
    before = path.read_bytes()
    assert not config.initialize() and before == path.read_bytes()
    assert path.stat().st_mode & 0o777 == 0o600


def test_terms():
    assert terms("Fix Login login") == terms("LOGIN")
    assert "login" not in terms("login")
    assert not terms("fix the bug")
    assert scope_for("/private/repo") != scope_for("/private/other")
    assert scope_for("any", True) == "demo"


@pytest.mark.parametrize(
    "status,executed,candidate",
    [
        ("failed", True, "passed"),
        ("proposal_ready", False, "passed"),
        ("proposal_ready", True, "failed"),
        ("needs_human_review", True, "passed"),
    ],
)
def test_unverified_never_learned(status, executed, candidate):
    assert (
        lesson_paths(
            {
                "status": status,
                "tests_executed": executed,
                "review": {"approved": True},
                "execution": {"baseline": "failed", "candidate": candidate},
            }
        )
        == []
    )


def test_api_locked(monkeypatch):
    with TestClient(create_app()) as client:
        monkeypatch.setenv("RP7_TOKEN", "")
        assert client.get("/api/v1/history/runs").status_code == 404
        monkeypatch.setenv("RP7_TOKEN", "x" * 32)
        assert client.get("/api/v1/history/runs").status_code == 401
        assert (
            client.get(
                "/api/v1/history/runs", headers={"Authorization": "Bearer wrong"}
            ).status_code
            == 401
        )


def test_missing_database(monkeypatch):
    monkeypatch.delenv("RP7_DATABASE_URL", raising=False)
    with pytest.raises(StorageError):
        Store(MemoryConfig(_env_file=None))


@pytest.fixture
def storage():
    if os.getenv("REPOPILOT_STORAGE_TEST") != "1":
        pytest.skip("Enable the disposable test scope with REPOPILOT_STORAGE_TEST=1")
    store = Store(MemoryConfig())
    store.migrate()
    scope = "test-" + uuid4().hex
    try:
        yield store, scope
    finally:
        with store.connection() as db:
            db.execute("DELETE FROM rp7.runs WHERE scope=%s", (scope,))


def test_schema_and_cache(storage):
    store, scope = storage
    store.migrate()
    assert store.health() == {"postgres": "ready", "schema": 1, "redis": "ready"}
    run = store.begin(scope, "abc", False, 0)
    assert store.detail(run)["cache"] == "miss"
    assert store.detail(run)["cache"] == "hit"
    store.event(run, "planner", {"attempts": 0})
    assert store.detail(run)["cache"] == "miss"
    assert store.detail(run)["events"][0]["agent"] == "planner"
    assert store.delete(run) == 0
    store.finish(run, {"status": "failed"})
    assert store.delete(run) == 1
    with pytest.raises(ResourceNotFound):
        store.detail(run)


def test_concurrent_event_order(storage):
    store, scope = storage
    run = store.begin(scope, "abc", False, 0)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda i: store.event(run, "planner", {"attempts": 0}), range(10)))
    assert [e["seq"] for e in store.detail(run)["events"]] == list(range(1, 11))


def test_optional_cache(storage):
    store, scope = storage
    run = store.begin(scope, "abc", False, 0)
    store.cache = configless_cache()
    assert store.health()["redis"] == "degraded"
    assert store.detail(run)["cache"] == "miss"


def configless_cache():
    import redis

    return redis.Redis(
        host="127.0.0.1",
        port=1,
        socket_connect_timeout=0.1,
        retry=redis.retry.Retry(redis.backoff.NoBackoff(), 0),
    )


def test_api_read(storage):
    store, scope = storage
    run = store.begin(scope, "abc", False, 0)
    token = MemoryConfig().token.get_secret_value()
    with TestClient(create_app(), headers={"Authorization": "Bearer " + token}) as client:
        assert client.get("/api/v1/history/runs?limit=0").status_code == 422
        assert client.get("/api/v1/history/runs").status_code == 200
        response = client.get(f"/api/v1/history/runs/{run}")
        assert response.json()["scope"] == scope
        assert client.get(f"/api/v1/history/runs/{uuid4()}").status_code == 404
        assert client.get("/api/v1/history/health").json()["postgres"] == "ready"


async def test_learning_across_runs(storage, tmp_path):
    store, scope = storage
    repo = RepositoryIndex(fixture(tmp_path))
    runner = DockerRunner()
    runner.run = AsyncMock(
        side_effect=[Result(s) for s in ["failed", "failed", "failed", "passed"]]
    )
    out = await run_workflow(repo, ISSUE, DemoProvider(), runner=runner, store=store, scope=scope)
    run = UUID(out["run_id"])
    record = store.detail(run)
    assert record["status"] == "proposal_ready"
    assert [event["agent"] for event in record["events"]] == out["trace"]
    assert "repair" in [e["outcome"] for e in record["events"]]
    saved = json.dumps(record, default=str)
    assert ISSUE not in saved and "return a" not in saved
    assert store.recall(scope, ISSUE)[0]["paths"] == ["math_ops.py"]
    assert store.recall(scope + "other", ISSUE) == []
    assert store.recall(scope, "unrelated authentication") == []

    class Spy(DemoProvider):
        async def structured(self, system, user, schema):
            if schema.__name__ in {"Plan", "Proposal"}:
                assert json.loads(user)["memory"][0]["paths"] == ["math_ops.py"]
            return await super().structured(system, user, schema)

    second = await run_workflow(repo, ISSUE, Spy(), store=store, scope=scope)
    assert store.detail(UUID(second["run_id"]))["recalled"] == 1
    assert store.delete(run) == 1
    assert store.recall(scope, ISSUE) == []


async def test_interruption(storage, tmp_path):
    store, scope = storage

    class Broken(DemoProvider):
        async def structured(self, *args):
            raise RuntimeError("private")

    with pytest.raises(RuntimeError):
        await run_workflow(
            RepositoryIndex(fixture(tmp_path)), ISSUE, Broken(), store=store, scope=scope
        )
    row = next(r for r in store.recent(100) if r["scope"] == scope)
    assert row["status"] == "interrupted" and row["error_code"] == "INTERRUPTED"
