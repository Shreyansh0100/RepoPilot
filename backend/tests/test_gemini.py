"""Exercise Google's SDK serialization with both HTTP transports intercepted."""

import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.graph.state import Finding, Plan, Proposal, Review
from app.graph.state import TestPlan as RegressionPlan
from app.graph.workflow import run_workflow
from app.llm.factory import create_encoder, create_provider, selected
from app.llm.meter import LiveError
from app.llm.policy import ModelDisabled
from app.llm.providers import gemini as g
from app.repository.index import RepositoryIndex
from app.studio.demo import fixture
from app.studio.server import create_studio
from app.validation import gemini as session

KEY = "fixture-only-gemini-key-000000"


@pytest.fixture
def wire(monkeypatch):
    monkeypatch.setattr(g, "_INTERVAL", 0)
    for field in ("_key", "_next", "_halted"):
        monkeypatch.setattr(g, field, getattr(g, field))
    for var in (
        "GOOGLE_API_KEY",
        "GEMINI_API_KEY",
        "GOOGLE_GEMINI_BASE_URL",
        "GOOGLE_GENAI_USE_VERTEXAI",
        "GOOGLE_GENAI_USE_ENTERPRISE",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("REPOPILOT_PROVIDER", "gemini")
    monkeypatch.setenv("REPOPILOT_ALLOW_PAID", "0")
    g.activate(KEY)
    calls = []
    replies = []

    def respond(request):
        assert request.url.host == "generativelanguage.googleapis.com"
        assert KEY not in str(request.url)
        data = json.loads(request.content)
        calls.append(data)
        if "EmbedContents" in request.url.path:
            assert g.EMBED in request.url.path
            return httpx.Response(
                200,
                json={"embeddings": [{"values": [0.3] * 768} for _ in data["requests"]]},
                request=request,
            )
        assert g.CHAT in request.url.path
        value = replies.pop(0)
        if isinstance(value, int):
            return httpx.Response(
                value, json={"error": {"code": value, "message": KEY}}, request=request
            )
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {"role": "model", "parts": [{"text": json.dumps(value)}]},
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 100,
                    "candidatesTokenCount": 4,
                    "totalTokenCount": 104,
                },
            },
            request=request,
        )

    async def send(self, request, **kwargs):
        return respond(request)

    monkeypatch.setattr(httpx.Client, "send", lambda self, request, **kwargs: respond(request))
    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    return calls, replies


def ask():
    provider = create_provider(get_settings())
    answer = asyncio.run(provider.structured("plan", "test", Plan))
    return answer, provider.meter.report()


def test_request(wire):
    calls, replies = wire
    replies.append({"steps": ["Inspect"], "query": "hello"})
    answer, meter = ask()
    assert answer.query == "hello"
    assert calls[0]["generationConfig"]["responseJsonSchema"]["title"] == "Plan"
    assert meter["input_tokens"] == 100 and meter["estimated_usd"] is None
    assert KEY not in json.dumps(meter)


def test_embedding(wire):
    encoder = create_encoder(get_settings())
    assert len(encoder.embed(["one", "two"])) == 2
    assert len(encoder.embed(["three"])[0]) == 768
    with pytest.raises(LiveError, match="EMBED_LIMIT"):
        encoder.embed(["four"] * 33)


@pytest.mark.parametrize(
    ("status", "code"),
    [(400, "REQUEST"), (403, "ACCESS"), (404, "MODEL"), (429, "QUOTA"), ({}, "SCHEMA")],
)
def test_errors(wire, status, code):
    calls, replies = wire
    replies.append(status)
    with pytest.raises(LiveError, match=code) as err:
        ask()
    assert KEY not in err.value.public_message
    if status == 429:
        assert not g.available()
        with pytest.raises(LiveError, match="QUOTA"):
            g.GeminiEncoder().embed(["test"])
    assert len(calls) == 1


def test_retry(wire):
    wire[1].extend([503, {"steps": ["Inspect"], "query": "hello"}])
    assert ask()[1]["requests"] == 2


def test_selection(wire, monkeypatch):
    monkeypatch.delenv("REPOPILOT_PROVIDER")
    assert selected() == "openai"
    with pytest.raises(ModelDisabled):
        create_provider(get_settings())
    with pytest.raises(LiveError):
        selected("other")
    with pytest.raises(LiveError):
        g.activate("short")
    monkeypatch.setattr(g, "_key", None)
    with pytest.raises(LiveError, match="GEMINI_DISABLED"):
        g.client()


def test_consent(wire, monkeypatch):
    monkeypatch.setattr(session.sys, "stdin", type("Input", (), {"isatty": lambda self: True})())
    monkeypatch.setattr("builtins.input", lambda _: "no")
    with pytest.raises(SystemExit, match="Cancelled"):
        session.confirm()


def test_studio(wire, tmp_path):
    with TestClient(
        create_studio(tmp_path, "private"), headers={"Authorization": "Bearer private"}
    ) as client:
        status = client.get("/studio-api/status").json()
        assert status["gemini_enabled"] and not status["live"] and KEY not in str(status)
        job = {
            "provider": "gemini",
            "source": "github",
            "issue": "hello",
            "consent": True,
            "url": "https://github.com/psf/requests",
        }
        for override in (
            {"consent": False},
            {"source": "local"},
            {"provider": "openai"},
            {"persist": True},
            {"sandbox": True},
        ):
            assert client.post("/studio-api/run", json=job | override).status_code == 400
    assert not wire[0]


def test_graph(wire, tmp_path):
    from app.studio.demo import ISSUE, Example

    example = Example()
    for schema in (
        Plan,
        Finding,
        Proposal,
        RegressionPlan,
        Review,
        Proposal,
        RegressionPlan,
        Review,
    ):
        wire[1].append(asyncio.run(example.structured("", "", schema)).model_dump())
    result = asyncio.run(
        run_workflow(RepositoryIndex(fixture(tmp_path)), ISSUE, create_provider(get_settings()), 2)
    )
    assert result["status"] == "proposal_ready"
    assert result["usage"]["provider"] == "gemini"


def test_request_cap(wire):
    provider = g.GeminiProvider(get_settings().model_copy(update={"llm_call_limit": 1}))
    wire[1].append({"steps": ["Inspect"], "query": "hello"})
    asyncio.run(provider.structured("plan", "first", Plan))
    with pytest.raises(LiveError, match="CALL_LIMIT"):
        asyncio.run(provider.structured("plan", "second", Plan))
    assert len(wire[0]) == 1


def test_length_validation(wire):
    wire[1].append({"steps": ["Inspect"], "query": "x" * 251})
    with pytest.raises(LiveError, match="SCHEMA"):
        ask()
    assert "maxLength" not in json.dumps(wire[0])


def test_session_conflict(wire, monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "different")
    with pytest.raises(LiveError, match="CONFLICT"):
        ask()
    assert not wire[0]


def test_hybrid(wire, tmp_path, monkeypatch):
    from dataclasses import replace

    from app.validation.cases import CASES

    idx = RepositoryIndex(fixture(tmp_path))
    sample = replace(CASES["sample"], target="sessions.py")
    monkeypatch.setitem(CASES, "sample", sample)
    assert session.semantic(idx)["requests"] == 2
    assert len(wire[0]) == 2
