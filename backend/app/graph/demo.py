"""A deterministic provider for the bundled example only."""

import subprocess
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

from app.graph.state import Finding, Plan, Proposal, Review, TestPlan

T = TypeVar("T", bound=BaseModel)
ISSUE = "Fix add returning the difference instead of the sum."


def fixture(root: Path) -> Path:
    path = root / "demo"
    path.mkdir()
    (path / "math_ops.py").write_text("def add(a, b):\n    return a - b\n")
    for args in [
        ["init"],
        ["add", "math_ops.py"],
        [
            "-c",
            "user.name=Demo",
            "-c",
            "user.email=demo@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "core.hooksPath=/dev/null",
            "commit",
            "-m",
            "demo",
        ],
    ]:
        subprocess.run(
            ["git", *args],
            cwd=path,
            check=True,
            capture_output=True,
            env={
                "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
                "GIT_CONFIG_GLOBAL": "/dev/null",
                "GIT_CONFIG_NOSYSTEM": "1",
            },
        )
    return path


class DemoProvider:
    def __init__(self):
        self.attempts = 0

    async def structured(self, system: str, user: str, schema: type[T]) -> T:
        if schema is Proposal:
            self.attempts += 1
        fixed = self.attempts >= 2
        outputs = {
            Plan: {"steps": ["Inspect add"], "query": "add"},
            Finding: {"supported": True, "diagnosis": "add subtracts b.", "citations": [1]},
            Proposal: {
                "rationale": "Use addition.",
                "edits": [
                    {
                        "source_id": 1,
                        "before": "return a - b",
                        "after": "return a + b" if fixed else "return abs(a + b)",
                    }
                ],
            },
            TestPlan: {
                "cases": ["negative sum", "positive sum"],
                "regression_test": "from math_ops import add\n\ndef test_add():\n    assert add(-4, 1) == -3\n    assert add(2, 3) == 5",
            },
            Review: {
                "approved": fixed,
                "feedback": "Handles signed inputs."
                if fixed
                else "Remove abs because negative sums must stay negative.",
            },
        }
        return schema.model_validate(outputs[schema])

    async def tool_demo(self, user: str) -> str:
        raise NotImplementedError
