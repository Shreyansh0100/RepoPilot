import json

import pytest
from fastapi.testclient import TestClient

from app.studio.server import create_studio


@pytest.fixture
def client(tmp_path):
    with TestClient(
        create_studio(tmp_path, "private"), headers={"Authorization": "Bearer private"}
    ) as browser:
        yield browser


def events(response):
    return [
        json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")
    ]


def test_stream(client):
    response = client.post("/studio-api/run", json={})
    assert response.headers["content-type"].startswith("text/event-stream")
    data = events(response)
    assert data[0]["type"] == "snapshot" and data[-1]["type"] == "done"
    result = data[-1]["result"]
    assert result["status"] == "proposal_ready" and result["attempts"] == 2
    assert [e["agent"] for e in data if e["type"] == "step"] == result["trace"]
    assert "return now < expires_at" in result["changes"][0]["after"]
    assert not result["tests_executed"] and "run_id" not in result


def test_no_repairs(client):
    result = events(client.post("/studio-api/run", json={"repairs": 0}))[-1]["result"]
    assert result["status"] == "needs_human_review"


@pytest.mark.parametrize("path", ["status", "memory", "runs"])
def test_auth(client, path):
    assert (
        client.get("/studio-api/" + path, headers={"Authorization": "Bearer wrong"}).status_code
        == 401
    )


def test_consent(client):
    for source in ("github", "local"):
        assert (
            client.post("/studio-api/run", json={"issue": "fix me", "source": source}).status_code
            == 400
        )
    assert (
        client.post(
            "/studio-api/run", json={}, headers={"Origin": "https://example.com"}
        ).status_code
        == 403
    )
    assert client.post("/studio-api/run", json={"repairs": 7}).status_code == 422


def test_static(client):
    from app.studio.server import DIST

    if DIST.is_dir():
        response = client.get("/studio/")
        assert response.status_code == 200 and "private" not in response.text
        assert client.get("/studio/.env").status_code == 404


def test_studio_sandbox(client):
    import os

    if os.getenv("REPOPILOT_DOCKER_TEST") != "1":
        pytest.skip("Requires local sandbox image")
    result = events(client.post("/studio-api/run", json={"sandbox": True}))[-1]["result"]
    assert result["execution"] == {"baseline": "failed", "candidate": "passed"}
    assert result["repair_history"][0]["agent"] == "testing"


def test_studio_history(client):
    import os

    if os.getenv("REPOPILOT_STORAGE_TEST") != "1":
        pytest.skip("Requires Phase 7 storage")
    assert len(client.get("/studio-api/activity").json()) == 14
    assert client.get("/studio-api/memory").status_code == 200
    assert client.get("/studio-api/runs").status_code == 200
