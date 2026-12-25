import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import AsyncMock

import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.graph.state import Plan
from app.graph.workflow import run_workflow
from app.llm.meter import LiveError, Meter
from app.llm.providers.openai import OpenAIProvider
from app.repository.index import RepositoryIndex
from app.sandbox.docker import Result
from app.validation import __main__ as cli
from app.validation.cases import CASES


def test_pricing():
    meter = Meter("gpt-4.1-mini", 1)
    row = meter.start("Plan")
    meter.collect(
        row,
        {"input_tokens": 1000, "output_tokens": 200, "input_token_details": {"cache_read": 500}},
    )
    assert meter.report()["estimated_usd"] == pytest.approx(0.00057)
    with pytest.raises(LiveError, match="CALL_LIMIT"):
        meter.start("Plan")


def test_missing_usage():
    meter = Meter("gpt-4.1-mini", 3)
    meter.start("Finding")
    assert meter.report()["estimated_usd"] is None
    assert meter.report()["missing_usage"] == 1


def test_unknown_model():
    meter = Meter("other", 1)
    meter.collect(meter.start("test"), {"input_tokens": 1, "output_tokens": 1})
    assert meter.report()["estimated_usd"] is None


def test_setup(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    secret = "sk-test-value-for-unit-test"
    monkeypatch.setattr(cli.getpass, "getpass", lambda _: secret)
    cli.configure()
    out = tmp_path / ".env.openai"
    assert out.stat().st_mode & 0o777 == 0o600
    assert secret not in capsys.readouterr().out
    with pytest.raises(SystemExit):
        cli.configure()


@pytest.mark.parametrize(
    "command", [["probe"], ["run", "sample"], ["run", "requests", "--sandbox", "--live"]]
)
def test_no_unintended_calls(command, monkeypatch):
    monkeypatch.setattr(cli.sys, "argv", ["test", *command])
    with pytest.raises(SystemExit) as exit_info:
        cli.main()
    assert exit_info.value.code == 2


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / CASES["sample"].target
    path.parent.mkdir(parents=True)
    path.write_text("def add_one(number):\n    return number + 1\n")
    for args in [
        ["init"],
        ["add", "."],
        [
            "-c",
            "user.name=Example",
            "-c",
            "user.email=example@example.invalid",
            "commit",
            "-m",
            "test",
        ],
    ]:
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)
    return RepositoryIndex(tmp_path)


def test_symbol_check(repo):
    assert cli.inspect_case(repo, CASES["sample"])["symbol"] == "add_one"
    with pytest.raises(SystemExit):
        cli.inspect_case(repo, CASES["requests"])


def test_snapshot_drift(repo, monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "DATA", tmp_path)
    monkeypatch.setattr(cli, "clone", lambda *_: repo.repository)
    monkeypatch.setattr(cli.sys, "argv", ["test", "run", "sample", "--live"])
    cli.save("sample.json", {"commit": "old"})
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 2


@pytest.fixture
def endpoint(monkeypatch):
    """Loopback only. Exercise the installed SDK and LangChain without external traffic."""
    import langchain_openai

    for var in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "OPENAI_BASE_URL",
        "OPENAI_API_BASE",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "false")
    responses = {
        "Plan": {"steps": ["inspect"], "query": "add_one"},
        "Finding": {"supported": True, "diagnosis": "step missing", "citations": [1]},
        "Proposal": {
            "rationale": "Add step",
            "edits": [
                {
                    "source_id": 1,
                    "before": "def add_one(number):\n    return number + 1",
                    "after": "def add_one(number, *, step=1):\n    return number + step",
                }
            ],
        },
        "TestPlan": {"cases": ["positive"], "regression_test": "def test_it(): pass"},
        "Review": {"approved": True, "feedback": "OK"},
    }
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_POST(self):
            req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            name = req["tools"][0]["function"]["name"]
            seen.append(name)
            if responses.get("error"):
                code = 401
                obj = {
                    "error": {
                        "message": "hidden provider text",
                        "type": "authentication_error",
                        "code": "invalid_api_key",
                    }
                }
            else:
                code = 200
                obj = {
                    "id": "chatcmpl-test",
                    "model": "gpt-5.4-mini",
                    "object": "chat.completion",
                    "created": 123,
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "tool_calls",
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "c",
                                        "type": "function",
                                        "function": {
                                            "name": name,
                                            "arguments": json.dumps(responses[name]),
                                        },
                                    }
                                ],
                            },
                        }
                    ],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
                }
            data = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    original = langchain_openai.ChatOpenAI

    def local(**kwargs):
        kwargs["base_url"] = f"http://127.0.0.1:{server.server_port}/v1"
        return original(**kwargs)

    monkeypatch.setattr(langchain_openai, "ChatOpenAI", local)
    # Only this fake-key fixture opts in after redirecting the SDK to loopback.
    monkeypatch.setenv("REPOPILOT_ALLOW_PAID", "1")
    try:
        yield seen, responses
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def provider(limit=10):
    return OpenAIProvider(
        Settings(
            _env_file=None,
            openai_api_key=SecretStr("fake"),
            llm_model="gpt-5.4-mini",
            llm_call_limit=limit,
        )
    )


async def test_sdk_workflow(repo, endpoint):
    seen, _ = endpoint
    out = await run_workflow(repo, CASES["sample"].issue, provider())
    assert out["status"] == "proposal_ready", out
    assert seen == ["Plan", "Finding", "Proposal", "TestPlan", "Review"]
    assert out["usage"]["input_tokens"] == 500 and out["usage"]["output_tokens"] == 100
    assert out["usage"]["estimated_usd"] == pytest.approx(0.000825)
    assert "number + step" in out["diff"]
    runner = AsyncMock()
    runner.run.side_effect = [Result("failed"), Result("passed")]
    assert await cli.acceptance(repo, out, runner) == {"baseline": "failed", "candidate": "passed"}


async def test_sdk_limit(repo, endpoint):
    seen, _ = endpoint
    out = await run_workflow(repo, CASES["sample"].issue, provider(1))
    assert out["error"] == "CALL_LIMIT" and seen == ["Plan"]


async def test_auth_error(endpoint):
    _, replies = endpoint
    replies["error"] = True
    with pytest.raises(LiveError, match="AUTH") as err:
        await provider().structured("system", "test", Plan)
    assert "hidden" not in err.value.public_message


async def test_preset_report(repo, endpoint, monkeypatch):
    monkeypatch.setattr(
        cli,
        "get_settings",
        lambda: Settings(
            _env_file=None,
            openai_api_key=SecretStr("fake"),
            llm_model="gpt-5.4-mini",
            llm_call_limit=10,
        ),
    )
    report, result = await cli.run_case(repo, CASES["sample"], False, 1)
    assert report["passed"] and report["acceptance"] == {"scope": "target_only"}
    assert report["mode"] == "static_preview" and report["usage"]["requests"] == 5
    assert result["diff"] not in json.dumps(report)


def test_studio_examples(tmp_path):
    from fastapi.testclient import TestClient

    from app.studio.server import create_studio

    with TestClient(
        create_studio(tmp_path, "pass"), headers={"Authorization": "Bearer pass"}
    ) as client:
        data = client.get("/studio-api/status").json()
        assert data["cases"]["sample"]["url"] == CASES["sample"].repo
        assert data["request_limit"] > 0 and "openai_api_key" not in data
