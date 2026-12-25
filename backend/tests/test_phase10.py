"""Phase 10, public code only and no network."""

from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.graph.demo import DemoProvider, fixture
from app.graph.state import Plan
from app.llm.meter import Meter
from app.llm.resume import Resume
from app.rag.chunker import CodeChunk
from app.rag.workspace import gather, related
from app.repository.index import RepositoryIndex
from app.studio import hosted, server
from app.studio.github import issue
from app.validation.cases import CASES
from app.validation.holdout import cases


def test_batch(tmp_path):
    repo = RepositoryIndex(fixture(tmp_path), focus="math_ops.py")
    expected = repo.read("math_ops.py")
    repo.prefetch(1_000_000)
    assert repo.read("math_ops.py") == expected and repo._blobs


def test_hybrid_cache(tmp_path):
    class Encoder:
        requests = 0
        model = "test"

        def embed(self, texts):
            self.requests += 1
            return [[1.0, 2.0] for _ in texts]

    repo = RepositoryIndex(fixture(tmp_path))
    state = {"issue": "math_ops.py fix add", "plan": {"query": "add"}}
    encoder = Encoder()
    a, b = (gather(repo, state, 8000, encoder, tmp_path / "store") for _ in range(2))
    assert a["evidence"] == b["evidence"] and b["evidence"][0]["file_path"] == "math_ops.py"
    assert b["retrieval"]["cache_hits"] == 1 and encoder.requests == 1
    assert b["retrieval"]["mode"] == "hybrid"


def test_dependencies():
    a = CodeChunk("a.py", "from b import thing\ndef main(): return thing()", 1, 2)
    b = CodeChunk("b.py", "def thing(): return 3", 1, 1)
    c = CodeChunk("c.py", "from a import main\nmain()", 1, 2)
    assert related(type("Index", (), {"chunks": [a, b, c]})(), a) == [b, c]


async def test_resume(tmp_path):
    provider = DemoProvider()
    provider.meter = Meter("mock", 10)
    provider.structured = AsyncMock(wraps=provider.structured)
    for commit in ["abc", "abc", "xyz"]:
        resume = Resume(provider, tmp_path, commit)
        assert (await resume.structured("plan", "issue", Plan)).query == "add"
    assert provider.structured.await_count == 2
    resume.finish({"status": "proposal_ready"})
    await resume.structured("plan", "issue", Plan)
    assert provider.structured.await_count == 3


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost",
        "https://github.com/x/y/issues/1?foo",
        "https://github.com/x/y/pull/1",
        "https://github.com/../y/issues/1",
    ],
)
async def test_issue_guard(url):
    with pytest.raises(HTTPException):
        await issue(url)


async def test_public_issue(monkeypatch):
    async def get(self, url, **kwargs):
        assert url == "https://api.github.com/repos/psf/requests/issues/1"
        return httpx.Response(
            200,
            request=httpx.Request("GET", url),
            json={"number": 1, "title": "Test", "body": "X" * 600},
        )

    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    data = await issue("https://github.com/psf/requests/issues/1")
    assert data["shortened"] and len(data["issue"]) == 500


def test_hosted(monkeypatch):
    host = "pilot.example.com"
    origin = "https://" + host
    for k, v in {
        "DOMAIN": host,
        "CLIENT_ID": "id",
        "CLIENT_SECRET": "private",
        "GITHUB_ID": "123",
        "GEMINI_FREE_CONFIRMED": "no",
    }.items():
        monkeypatch.setenv("RP10_" + k, v)
    auth = AsyncMock(side_effect=["999", "123"])
    monkeypatch.setattr(hosted, "identity", auth)
    with TestClient(hosted.application(), base_url=origin, follow_redirects=False) as client:
        api = "/studio-api/metrics"
        assert client.get(api).status_code == 401
        assert client.get("/oauth/callback?state=invalid&code=x").status_code == 403
        for status in (403, 303):
            params = parse_qs(urlparse(client.get("/login").headers["location"]).query)
            assert params["code_challenge_method"] == ["S256"]
            callback = "/oauth/callback?code=ok&state=" + params["state"][0]
            assert client.get(callback).status_code == status
            assert client.get(callback).status_code == 403
        assert client.get(api).status_code == 200
        assert client.post("/studio-api/run", json={}).status_code == 403
        headers = {"origin": origin}
        assert (
            client.post("/studio-api/run", headers=headers, json={"sandbox": True}).status_code
            == 400
        )
        assert "proposal_ready" in client.post("/studio-api/run", headers=headers, json={}).text
        assert client.post("/logout", headers=headers).status_code == 200
        assert client.get(api).status_code == 401


def test_holdout():
    data = list(cases())
    assert len(data) == len({x[2] for x in data}) == 50


def test_reviewed_scope(monkeypatch, tmp_path):
    monkeypatch.setattr(server.gemini, "available", lambda: True)

    async def stop(job, local, send):
        send({"type": "done", "result": {"status": "accepted"}})

    monkeypatch.setattr(server, "execute", stop)
    with TestClient(
        server.create_studio(tmp_path, "test"), headers={"authorization": "Bearer test"}
    ) as client:
        job = {
            "provider": "gemini",
            "source": "github",
            "sandbox": True,
            "issue": "fix",
            "consent": True,
            "url": CASES["sample"].repo,
            "persist": True,
            "save_public": True,
            "resume": True,
            "semantic": True,
        }
        assert "accepted" in client.post("/studio-api/run", json=job).text
        for update in ({"url": CASES["requests"].repo}, {"save_public": False}, {"consent": False}):
            assert client.post("/studio-api/run", json=job | update).status_code == 400


def test_multifile_patch(tmp_path):
    import subprocess
    from types import SimpleNamespace

    from app.agents.testing_agent import prepare
    from app.studio.github import patch_text

    before = {
        "core.py": "def twice(x): return x*2\n",
        "main.py": "from core import twice\nprint(twice(5))",
    }
    state = {"evidence": [], "proposal": {"edits": []}, "finding": {"citations": [1, 2]}}
    for i, (path, text) in enumerate(before.items(), 1):
        (tmp_path / path).write_text(text)
        state["evidence"].append({"id": i, "file_path": path, "content": text})
        state["proposal"]["edits"].append(
            {"source_id": i, "before": text, "after": text.replace("twice", "double")}
        )
    _, patched = prepare(state, SimpleNamespace(read=before.__getitem__))
    patch = patch_text([{"path": p, "before": before[p], "after": t} for p, t in patched.items()])
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "apply", "--check", "-"], cwd=tmp_path, input=patch.encode(), check=True)
    assert patch_text([{"path": "../oops"}]) == ""


def test_focus_keeps_late_path(monkeypatch, tmp_path):
    from app.repository import index

    def git(args, repo):
        if args[0] == "rev-parse":
            return b"0" * 40
        return b"".join(
            f"100644 blob {'0' * 40} 15\tsrc/file{i}.py\0".encode() for i in range(25100)
        )

    monkeypatch.setattr(index, "git", git)
    repo = RepositoryIndex(tmp_path, focus="Please inspect src/file25099.py")
    assert repo.truncated and len(repo.files) == 25000
    assert next(iter(repo.files)) == "src/file25099.py"


async def test_transient_details(monkeypatch):
    from app.core.config import get_settings
    from app.llm.meter import LiveError
    from app.llm.providers import gemini

    monkeypatch.setattr(gemini, "_next", 0)
    monkeypatch.setattr(gemini, "_halted", False)
    monkeypatch.setattr(gemini, "_INTERVAL", 0)

    def unavailable():
        raise gemini.errors.ServerError(503, {"error": {"message": "private context", "code": 503}})

    monkeypatch.setattr(gemini, "client", unavailable)
    provider = gemini.GeminiProvider(get_settings().model_copy(update={"llm_call_limit": 3}))
    with pytest.raises(LiveError) as exc:
        await provider.structured("plan", "task", Plan)
    assert "503" in exc.value.public_message and "private" not in exc.value.public_message
    assert [r["http_status"] for r in provider.meter.calls] == [503] * 3


@pytest.mark.parametrize("name", [".git", "..git", "...git"])
def test_invalid_repository_name(name):
    from app.core.exceptions import ValidationError
    from app.repository.github import github_url

    with pytest.raises(ValidationError):
        github_url(f"https://github.com/example/{name}")
