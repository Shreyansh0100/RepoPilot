import asyncio
import json
import subprocess
from unittest.mock import MagicMock

import pytest
from google.genai import types
from pydantic import ValidationError as Invalid

from app.core.config import get_settings
from app.core.exceptions import ValidationError
from app.graph.workflow import run_workflow
from app.investigation.actions import TOOLS, Action, decode
from app.investigation.loop import investigate
from app.investigation.tools import Toolkit
from app.llm.meter import LiveError, Meter
from app.llm.providers import gemini
from app.rag import grepai_index, grepai_mcp
from app.repository.index import RepositoryIndex
from app.studio.demo import ISSUE, fixture
from app.validation.phase20 import Script, demo


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("REPOPILOT_ALLOW_PAID", "0")
    fixture(tmp_path)
    (tmp_path / "handler.py").write_text(
        "from sessions import is_session_valid\n\ndef dispatch(s, now):\n    return is_session_valid(s, now)\n"
    )
    (tmp_path / "note.txt").write_text("not code")
    (tmp_path / "link.py").symlink_to("sessions.py")
    for args in [
        ["add", "."],
        ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-m", "add handler"],
    ]:
        subprocess.run(
            ["git", "-c", "core.hooksPath=/dev/null", *args],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )
    (tmp_path / "sessions.py").write_text("UNCOMMITTED")
    return RepositoryIndex(tmp_path)


def act(kind, arg, **kw):
    return Action(tool=kind, argument=arg, check="verify", **kw)


def finish(i=1, q="return now <= expires_at"):
    return act("finish", "expiry boundary", citations=[i], quotes=[q])


def model(*actions):
    m = Script()
    m.actions = iter(actions)
    return m


READ = act("read", "sessions.py")
STATE = {"issue": ISSUE, "plan": {"query": "expiry"}}


async def test_scripted(monkeypatch):
    monkeypatch.setenv("REPOPILOT_ALLOW_PAID", "0")
    r = await demo()
    assert r["attempts"] == 2 and r["verification"] == "unexecuted"
    assert r["investigation"]["decisions"] == 3


@pytest.mark.parametrize(
    ("tool", "arg", "target"),
    [
        ("definition", "is_session_valid", "sessions.py"),
        ("imports", "handler.py", "handler.py"),
        ("exact", "session.revoked", "sessions.py"),
        ("callers", "is_session_valid", "handler.py"),
        ("callees", "dispatch", "sessions.py"),
        ("search", "session.revoked", "sessions.py"),
        ("read", "sessions.py", "sessions.py"),
    ],
)
def test_navigation(repo, tool, arg, target):
    hits, route, _ = Toolkit(repo, ISSUE).execute(act(tool, arg))
    assert hits[0].file_path == target and "UNCOMMITTED" not in hits[0].content
    if tool == "search":
        assert route == "lexical/unavailable"


@pytest.mark.parametrize(
    "path", ["../sessions.py", "note.txt", "link.py", "/etc/passwd", ".git/config"]
)
def test_confined(repo, path):
    assert not Toolkit(repo, ISSUE).execute(act("read", path))[0]


def test_paths(repo):
    assert sorted(Toolkit(repo, ISSUE).execute(act("files", "."))[2]) == [
        "handler.py",
        "sessions.py",
    ]


def test_typed():
    for kw in ({"line": 0}, {"line": 2}, {"shell": "ls"}, {"citations": [1]}):
        with pytest.raises(Invalid):
            act("files", ".", **kw)
    with pytest.raises(Invalid):
        act("shell", "anything")
    with pytest.raises(ValueError):
        grepai_mcp.trace(None, "write", "bad")


@pytest.mark.parametrize("kind", ["search", "callers", "callees"])
def test_external_locator(repo, monkeypatch, kind):
    p = "sessions.py"
    files = {p: repo.files[p].oid}
    monkeypatch.setattr(grepai_index, "ready", lambda sha: (repo.repository, {"files": files}))
    row = {"file_path": p, "start_line": 1, "end_line": 4, "content": "FORGED"}
    monkeypatch.setattr(grepai_mcp, "search", lambda *args: [row])
    monkeypatch.setattr(grepai_mcp, "trace", lambda *args: {kind: [{kind[:-1]: row}]})
    k = Toolkit(repo, ISSUE)
    hits, route, _ = k.execute(act(kind, "session"))
    assert route == "mcp" and "FORGED" not in hits[0].content
    files[p] = "stale"
    assert k.execute(act(kind, "session"))[1].endswith("/no_verified_hits")


async def test_retry_and_dedup(repo):
    r = await investigate(
        repo, STATE, model(READ, READ, finish(4), finish(q="invented"), finish()), 8000
    )
    assert r["finding"]["citations"] == [1]
    assert [s["result"] for s in r["investigation"]["steps"]] == [
        "found",
        "duplicate",
        "invalid_citations",
        "invalid_citations",
    ]


async def test_cross_file(repo):
    r = await investigate(repo, STATE, model(act("read", "handler.py"), READ, finish(2)), 8000)
    assert [e["id"] for e in r["evidence"]] == [2, 1]


async def test_abstain(repo):
    r = await run_workflow(
        repo, ISSUE, model(finish(), act("abstain", "insufficient source")), iterative=True
    )
    assert (
        r["status"] == "needs_human_review"
        and "proposal" not in r
        and r["verification"] == "blocked"
    )


async def test_budget(repo):
    r = await investigate(repo, STATE, model(*([READ] * 6)), 1)
    assert not r["evidence"] and r["investigation"]["stop"] == "decision_limit"


async def test_reserve(repo):
    m = model()
    m.meter = Meter("gemini-example", 3)
    r = await investigate(repo, STATE, m, 8000)
    assert r["investigation"]["decisions"] == 0


async def test_provider_failure(repo):
    class Error:
        async def structured(self, *args):
            raise LiveError("QUOTA", "secret")

    r = await investigate(repo, STATE, Error(), 8000)
    assert r["error"] == "QUOTA" and "secret" not in json.dumps(r)


async def test_timeout(repo):
    class Slow:
        async def structured(self, *args):
            await asyncio.sleep(10)

    r = await investigate(repo, STATE, Slow(), 8000, seconds=0.01)
    assert r["investigation"]["stop"] == "deadline"


async def test_policy(repo, monkeypatch):
    m = model()
    m.meter = Meter("gpt-4.1-mini", 10)
    with pytest.raises(ValidationError):
        await run_workflow(repo, ISSUE, m, iterative=True)
    monkeypatch.setenv("REPOPILOT_ALLOW_PAID", "1")
    with pytest.raises(ValidationError):
        await run_workflow(repo, ISSUE, Script(), iterative=True)


async def test_recovery(repo):
    r = await run_workflow(repo, ISSUE, Script(), iterative=True, recovery=True)
    assert r["assessment"]["coverage"]["files_in_evidence"] == 1


async def test_sdk(monkeypatch):
    conn = MagicMock()
    monkeypatch.setattr(gemini, "client", lambda: conn)
    monkeypatch.setattr(gemini, "_next", 0)
    monkeypatch.setattr(gemini, "_halted", False)
    part = types.Part.from_function_call(
        name="read", args={"argument": "sessions.py", "check": "source", "line": 1}
    )
    response = types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(parts=[part]), finish_reason="STOP")],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=30, candidates_token_count=20
        ),
    )

    async def generate(**kwargs):
        cfg = kwargs["config"]
        assert cfg.automatic_function_calling.disable
        assert {d.name for d in cfg.tools[0].function_declarations} == set(TOOLS)
        return response

    conn.__enter__.return_value.aio.__aenter__.return_value.models.generate_content = generate
    m = gemini.GeminiProvider(get_settings())
    a = await m.structured("choose", "{}", Action)
    assert a.line == 1 and m.meter.report()["requests"] == 1
    response.candidates[0].content.parts.append(part)
    with pytest.raises(ValueError):
        decode(response)


async def test_adaptive_model(repo):
    class Adaptive:
        async def structured(self, system, user, schema):
            payload = json.loads(user)
            if not payload["history"]:
                return act("exact", "nonexistent_helper(")
            if not payload["evidence"]:
                assert payload["history"][-1]["result"] == "no_new_evidence"
                return act("definition", "dispatch")
            if len(payload["evidence"]) == 1:
                assert "is_session_valid" in payload["evidence"][0]["content"]
                return act("callees", "dispatch")
            return finish(2)

    r = await investigate(repo, STATE, Adaptive(), 8000)
    assert r["evidence"][0]["file_path"] == "sessions.py"
    assert r["finding"]["citations"] == [2]


def test_studio_options(tmp_path):
    from fastapi.testclient import TestClient

    from app.studio.server import create_studio

    with TestClient(
        create_studio(tmp_path, "test"), headers={"Authorization": "Bearer test"}
    ) as client:
        for params in [
            {},
            {"source": "github", "provider": "openai"},
            {"source": "github", "provider": "gemini", "resume": True},
            {"source": "github", "provider": "gemini", "semantic": True},
        ]:
            r = client.post("/studio-api/run", json={"iterative": True, **params})
            assert r.status_code == 400 and "Investigation" in r.text


async def test_sdk_transport(monkeypatch):
    import httpx
    from google import genai

    def respond(request):
        body = json.loads(request.content)
        assert len(body["tools"][0]["functionDeclarations"]) == 10
        assert body["toolConfig"]["functionCallingConfig"]["mode"] == "ANY"
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "role": "model",
                            "parts": [
                                {
                                    "functionCall": {
                                        "name": "read",
                                        "args": {
                                            "argument": "sessions.py",
                                            "check": "boundary",
                                            "line": 1.0,
                                        },
                                    }
                                }
                            ],
                        },
                    }
                ],
                "usageMetadata": {"promptTokenCount": 9, "candidatesTokenCount": 4},
            },
        )

    def client():
        return genai.Client(
            api_key="fixture",
            vertexai=False,
            http_options=types.HttpOptions(
                client_args={"trust_env": False, "transport": httpx.MockTransport(respond)},
                async_client_args={"transport": httpx.MockTransport(respond), "trust_env": False},
            ),
        )

    monkeypatch.setattr(gemini, "client", client)
    monkeypatch.setattr(gemini, "_next", 0)
    monkeypatch.setattr(gemini, "_halted", False)
    m = gemini.GeminiProvider(get_settings())
    a = await m.structured("choose", "{}", Action)
    assert a.tool == "read" and a.line == 1


async def test_budget_enforced_after_planning(repo):
    class Limited(Script):
        def __init__(self):
            super().__init__()
            self.meter = Meter("gemini-example", 20)

        async def structured(self, system, user, schema):
            row = self.meter.start(schema.__name__)
            self.meter.collect(row, {"input_tokens": 24000, "output_tokens": 1})
            return await super().structured(system, user, schema)

    r = await run_workflow(repo, ISSUE, Limited(), iterative=True)
    assert r["error"] == "TOKEN_LIMIT" and r["usage"]["limit"] == 10
    assert r["usage"]["requests"] == 1 and r["status"] == "needs_human_review"


async def test_local_studio_route(repo, monkeypatch):
    from app.studio import server
    from app.studio.operations import CURRENT

    monkeypatch.setattr(server, "clone", lambda *args: repo.repository)
    monkeypatch.setattr(server, "create_provider", lambda *args: Script())
    output = []
    token = CURRENT.set(None)
    try:
        await server.execute(
            server.Job(
                source="github",
                provider="gemini",
                iterative=True,
                issue=ISSUE,
                url="https://github.com/example/sample",
                consent=True,
            ),
            repo.repository,
            output.append,
        )
    finally:
        CURRENT.reset(token)
    result = output[-1]["result"]
    assert result["investigation"]["stop"] == "cited" and result["verification"] == "unexecuted"


async def test_symbol_search_with_mcp_miss(repo, monkeypatch):
    def forbidden(*args):
        raise AssertionError("Expected committed definition before MCP")

    monkeypatch.setattr(Toolkit, "remote", forbidden)
    hits, route, _ = Toolkit(repo, ISSUE).execute(act("search", "is_session_valid"))
    assert route == "ast_symbol"
    assert "def is_session_valid(" in hits[0].content
    assert "return is_session_valid(" in hits[1].content


async def test_model_must_decide(repo):
    from app.investigation.actions import declarations

    class Model:
        def __init__(self):
            self.rounds = 0

        async def structured(self, system, user, schema):
            self.rounds += 1
            names = {d.name for d in declarations()}
            if self.rounds == 1:
                return act("search", "is_session_valid")
            assert "search" not in names
            if self.rounds == 6:
                assert names == {"finish", "abstain"}
                return finish()
            return act("files", str(self.rounds))

    r = await investigate(repo, STATE, Model(), 8000)
    assert r["investigation"]["stop"] == "cited"
    assert len(declarations()) == 10


async def test_final_quote_still_checked(repo):
    r = await investigate(repo, STATE, model(*([READ] * 5), finish(q="never appeared")), 8000)
    assert r["investigation"]["stop"] == "invalid_citations" and "finding" not in r


def test_next_call_same_function(repo):
    kit = Toolkit(repo, "where is validation before shipping orders?")
    kit.loaded = True
    kit.sources = {
        "handler.py": "def validate():\n    return 1\ndef job():\n    validate()\n"
        + "    pass\n" * 40
        + "    shipping()\n"
    }
    hits = kit.symbol_context("validate")
    assert len(hits) == 3 and "shipping()" in hits[2].content
