import pytest

from app.core.config import Settings
from app.core.exceptions import ConfigurationError, ValidationError
from app.llm.context_manager import build_context
from app.llm.factory import create_provider
from app.llm.retry import retry_transient
from app.llm.structured_outputs import InvestigationPlan
from app.prompts.loader import load_prompt
from app.tools.registry import lookup_capability


def test_context():
    assert "short" in build_context("sys", "bug", ["x" * 100, "short"], 60, len)
    with pytest.raises(ValidationError):
        build_context("sys", "bug", [], 1, len)


def test_schema():
    assert InvestigationPlan(summary="bug", steps=["inspect"]).steps == ["inspect"]


def test_missing_key():
    with pytest.raises(ConfigurationError):
        create_provider(Settings(_env_file=None, openai_api_key=None))


def test_tools():
    assert lookup_capability("health").startswith("GET")
    assert lookup_capability("unknown") == "No matching capability"
    assert "untrusted" in load_prompt("planner")


@pytest.mark.asyncio
async def test_retry():
    calls = 0

    async def operation():
        nonlocal calls
        calls += 1
        if calls == 1:
            raise TimeoutError()
        return 42

    assert await retry_transient(operation, (TimeoutError,)) == 42
    assert calls == 2
