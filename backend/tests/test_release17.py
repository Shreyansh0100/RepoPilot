"""Hosted response policy and session lifecycle with a simulated operator."""

from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from app.studio import hosted

ORIGIN = "https://pilot.example.com"
API = "/studio-api/metrics"


@pytest.fixture
def client(monkeypatch):
    for name, value in {
        "DOMAIN": "pilot.example.com",
        "CLIENT_ID": "fixture",
        "CLIENT_SECRET": "fixture",
        "GITHUB_ID": "123",
        "GEMINI_FREE_CONFIRMED": "no",
    }.items():
        monkeypatch.setenv("RP10_" + name, value)
    monkeypatch.setattr(hosted, "identity", AsyncMock(return_value="123"))
    with TestClient(hosted.application(), base_url=ORIGIN, follow_redirects=False) as session:
        yield session


@pytest.mark.parametrize(
    ("path", "status"),
    [(API, 401), ("/oauth/callback", 403), ("/login", 303), ("/", 303)],
)
def test_policy(client, path, status):
    response = client.get(path)
    assert response.status_code == status
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_login_methods(client):
    for path in ("/login", "/oauth/callback"):
        assert client.post(path, headers={"origin": ORIGIN}).status_code == 403
        assert client.head(path).status_code == 403
    hosted.identity.assert_not_awaited()


def callback(client):
    location = client.get("/login").headers["location"]
    return "/oauth/callback?code=test&state=" + parse_qs(urlsplit(location).query)["state"][0]


def test_expiration(client, monkeypatch):
    now = 10
    monkeypatch.setattr(hosted, "monotonic", lambda: now)
    path = callback(client)
    now += 300
    assert client.get(path).status_code == 403
    hosted.identity.assert_not_awaited()
    assert client.get(callback(client)).status_code == 303
    now += 3599
    assert client.get(API).status_code == 200
    now += 1
    assert client.get(API).status_code == 401


def test_rotation_and_logout(client):
    assert client.get(callback(client)).status_code == 303
    old = client.cookies[hosted.SESSION]
    assert client.get(callback(client)).status_code == 303
    current = client.cookies[hosted.SESSION]
    assert old != current
    assert client.get(API, headers={"cookie": f"{hosted.SESSION}={old}"}).status_code == 401
    assert client.post("/logout", headers={"origin": ORIGIN}).status_code == 200
    assert client.get(API, headers={"cookie": f"{hosted.SESSION}={current}"}).status_code == 401


def test_showcase_is_static(client):
    page = client.get("/showcase")
    assert page.status_code == 200 and "SCRIPTED WALKTHROUGH" in page.text
    assert "default-src 'none'" in page.headers["content-security-policy"]
    assert "set-cookie" not in page.headers and "<script" not in page.text
    assert "max-age" in page.headers["strict-transport-security"]
    assert "fixture" not in page.text.replace("fixed fixture", "")
    assert client.head("/showcase").content == b""
    assert client.get(API).status_code == 401
    hosted.identity.assert_not_awaited()


@pytest.mark.parametrize(
    "path", ["/showcase/", "/showcase/api", "/showcase.html", "/showcase-private"]
)
def test_public_scope(client, path):
    assert client.get(path).status_code == 303
    assert client.post("/showcase", headers={"origin": ORIGIN}).status_code == 403
    assert client.get("/showcase", headers={"host": "other.invalid"}).status_code == 403
