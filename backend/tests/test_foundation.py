import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.core.exceptions import ResourceNotFound
from app.main import create_app


@pytest.mark.parametrize("kwargs", [{"port": 0}, {"port": 65536}, {"environment": "bad"}])
def test_invalid(kwargs):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **kwargs)


def test_settings(monkeypatch):
    monkeypatch.setenv("APP_NAME", "Test")
    get_settings.cache_clear()
    assert get_settings().app_name == "Test"
    assert get_settings() is get_settings()
    get_settings.cache_clear()


def test_api():
    app = create_app(Settings(_env_file=None, environment="testing"))

    @app.get("/missing")
    def missing():
        raise ResourceNotFound("private detail")

    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        for suffix in ("", "/live", "/ready"):
            response = client.get("/api/v1/health" + suffix)
            assert response.status_code == 200
            assert response.json()["status"] == "healthy"
        assert client.get("/unknown").status_code == 404
        assert client.get("/missing").json()["error"]["code"] == "RESOURCE_NOT_FOUND"
    assert not app.state.ready
