"""A deterministic public-repository workflow with no model client."""

import argparse
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.core.exceptions import RepoPilotError
from app.graph.state import Finding, Plan, Proposal, Review, TestPlan
from app.graph.workflow import run_workflow
from app.llm.base import T
from app.repository.github import clone
from app.repository.index import RepositoryIndex
from app.sandbox.docker import DockerRunner
from app.validation.__main__ import acceptance
from app.validation.cases import CASES

CASE = CASES["sample"]
BEFORE = "def add_one(number):\n    return number + 1"
AFTER = "def add_one(number, *, step=1):\n    return number + step"
# These three source blobs were inspected. Exclude noxfile, other modules and hooks.
REVIEWED = {
    "src/sample/__init__.py": "c8f10649946fda329ad70975b0c82629bfcb5859",
    "src/sample/simple.py": "c929f885b60a11bfc703f7b358bb2b1dc7d10253",
    "tests/test_simple.py": "b7a0ee3a65de8d46c15df764b83505d2f9b6ff4e",
}


class Replay:
    async def structured(self, system: str, user: str, schema: type[T]) -> T:
        if schema is Finding:
            first = json.loads(user)["evidence"][0]
            if first["file_path"] != CASE.target or BEFORE not in first["content"]:
                raise ValueError("Expected implementation was not ranked first.")
        replies = {
            Plan: {"steps": ["Inspect the addition helper"], "query": CASE.symbol},
            Finding: {
                "diagnosis": "The increment is fixed at one.",
                "supported": True,
                "citations": [1],
            },
            Proposal: {
                "rationale": "Use a keyword-only increment.",
                "edits": [{"source_id": 1, "before": BEFORE, "after": AFTER}],
            },
            TestPlan: {
                "cases": ["custom step"],
                "regression_test": "from sample.simple import add_one\n\ndef test_step():\n    assert add_one(3, step=2) == 5\n",
            },
            Review: {"approved": True, "feedback": "The previous default is retained."},
        }
        return schema.model_validate(replies[schema])

    async def tool_demo(self, user: str) -> str:
        raise NotImplementedError


async def verify(path: Path, runner: DockerRunner) -> dict:
    repo = RepositoryIndex(path)
    if repo.truncated or any(
        p not in repo.files or repo.files[p].oid != oid for p, oid in REVIEWED.items()
    ):
        raise ValueError("Sample sources changed. Review the new blobs before running Docker.")
    repo.files = {p: repo.files[p] for p in REVIEWED}
    result = await run_workflow(repo, CASE.issue, Replay(), max_repairs=0, runner=runner)
    expected = {"baseline": "failed", "candidate": "passed", "suite": "passed"}
    if result["status"] != "proposal_ready" or result.get("execution") != expected:
        raise ValueError(f"Replay stopped: {result['status']} {result.get('execution', {})}")
    check = await acceptance(repo, result, runner)
    if check != {"baseline": "failed", "candidate": "passed"}:
        raise ValueError(f"Independent check failed: {check}")
    return {
        "mode": "scripted",
        "commit": repo.commit,
        "file_count": len(repo.files),
        "trace": result["trace"],
        "execution": result["execution"],
        "acceptance": check,
        "model_calls": 0,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", type=Path, help="Existing sampleproject Git repository")
    args = parser.parse_args()
    try:
        with TemporaryDirectory(prefix="rp9-replay-") as tmp:
            path = args.local or clone(CASE.repo, Path(tmp))
            print(json.dumps(asyncio.run(verify(path, DockerRunner())), indent=2))
    except RepoPilotError as exc:
        parser.exit(1, exc.public_message + "\n")
    except ValueError as exc:
        parser.exit(1, str(exc) + "\n")


if __name__ == "__main__":
    main()
