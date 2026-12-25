"""A repeatable edge case for the UI. Only the model replies are scripted."""

import subprocess
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

from app.graph.state import Finding, Plan, Proposal, Review, TestPlan

T = TypeVar("T", bound=BaseModel)
ISSUE = "Fix expired sessions passing validation"
SOURCE = '''def is_session_valid(session, now):
    """Check whether a session is still active."""
    if session.revoked:
        return False

    expires_at = session.expires_at
    return now <= expires_at
'''
TEST = """from types import SimpleNamespace
from sessions import is_session_valid


def test_expiry_boundary():
    session = SimpleNamespace(expires_at=100, revoked=False)
    assert is_session_valid(session, 99)
    assert not is_session_valid(session, 100)
    assert not is_session_valid(session, 101)


def test_revoked_session():
    session = SimpleNamespace(expires_at=100, revoked=True)
    assert not is_session_valid(session, 99)
"""


def fixture(path: Path) -> Path:
    (path / "sessions.py").write_text(SOURCE)
    for args in [
        ["init", "-b", "main"],
        ["add", "sessions.py"],
        [
            "-c",
            "user.name=RepoPilot",
            "-c",
            "user.email=demo@example.invalid",
            "commit",
            "-m",
            "Session validation",
        ],
    ]:
        subprocess.run(
            ["git", "-c", "core.hooksPath=/dev/null", *args],
            cwd=path,
            check=True,
            capture_output=True,
            timeout=10,
            env={
                "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
                "GIT_CONFIG_GLOBAL": "/dev/null",
                "GIT_CONFIG_NOSYSTEM": "1",
            },
        )
    return path


class Example:
    def __init__(self):
        self.attempt = 0

    async def structured(self, system: str, user: str, schema: type[T]) -> T:
        if schema is Proposal:
            self.attempt += 1
        good = self.attempt >= 2
        responses = {
            Plan: {
                "steps": [
                    "Locate the session validator.",
                    "Check the exact expiration boundary.",
                    "Verify revoked sessions stay invalid.",
                ],
                "query": "is_session_valid",
            },
            Finding: {
                "supported": True,
                "diagnosis": "The validator accepts a session at its exact expiration time. The comparison must exclude that boundary.",
                "citations": [1],
            },
            Proposal: {
                "rationale": "Use a strict comparison so a session expires exactly on time."
                if good
                else "Exclude the exact expiration time.",
                "edits": [
                    {
                        "source_id": 1,
                        "before": "return now <= expires_at",
                        "after": "return now < expires_at" if good else "return now != expires_at",
                    }
                ],
            },
            TestPlan: {
                "cases": [
                    "Before expiration",
                    "Exact expiration",
                    "After expiration",
                    "Revoked session",
                ],
                "regression_test": TEST,
            },
            Review: {
                "approved": good,
                "feedback": "The strict comparison handles expiry and preserves the revocation check."
                if good
                else "A not-equal check still accepts sessions after expiry. Use a strict less-than comparison.",
            },
        }
        return schema.model_validate(responses[schema])

    async def tool_demo(self, user: str) -> str:
        raise NotImplementedError
