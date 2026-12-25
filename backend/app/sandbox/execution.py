"""Compare a regression on the pinned commit and the proposed Python tree."""

import ast
from pathlib import PurePosixPath

from app.core.exceptions import ValidationError
from app.graph.state import WorkflowState
from app.repository.index import RepositoryIndex
from app.sandbox.docker import DockerRunner


def snapshot(repo: RepositoryIndex) -> dict[str, str]:
    selected = [f for f in repo.files.values() if f.path.endswith(".py")]
    if repo.truncated or len(selected) > 500 or sum(f.size for f in selected) > 2_000_000:
        raise ValueError("Snapshot exceeds sandbox limits.")
    files = {}
    for f in selected:
        if (
            any(p in {"", ".", ".."} or p.startswith(".") for p in f.path.split("/"))
            or "\\" in f.path
            or f.path == "_repopilot_regression.py"
            or len(f.path.encode()) > 1024
        ):
            raise ValueError("Unsupported Python path.")
        files[f.path] = repo.read(f.path)
    return files


def is_test(path: str) -> bool:
    name = PurePosixPath(path).name
    return name.startswith("test_") or name.endswith("_test.py")


def editable_source(path: str) -> bool:
    """Apply the same file policy before generation, before tests and at execution."""
    file = PurePosixPath(path)
    return (
        file.suffix == ".py"
        and file.name != "conftest.py"
        and not is_test(path)
        and not {"tests", "test"}.intersection(file.parts[:-1])
    )


async def validate(
    repo: RepositoryIndex, changes: dict[str, str], test: str, runner: DockerRunner
) -> WorkflowState:
    report: dict = {}
    result: WorkflowState = {"execution": report, "tests_executed": False}
    try:
        original = snapshot(repo)
    except (ValidationError, ValueError):
        return {**result, "status": "failed", "error": "SANDBOX_SNAPSHOT_UNSUPPORTED"}
    if (
        not changes
        or not changes.keys() <= original.keys()
        or any(not editable_source(p) for p in changes)
    ):
        return {**result, "status": "failed", "error": "SANDBOX_REQUIRES_PYTHON_SOURCE_EDITS"}
    try:
        ast.parse(test)
    except (SyntaxError, ValueError, RecursionError):
        return {
            **result,
            "feedback": "Provide a syntactically valid pytest regression without Markdown.",
        }
    candidate = {**original, **changes}
    stages: list[tuple[str, dict[str, str], str | None]] = [
        ("baseline", original, test),
        ("candidate", candidate, test),
    ]
    if any(is_test(path) for path in original):
        stages.append(("suite", candidate, None))
    for stage, files, regression in stages:
        run = await runner.run(files, regression)
        report[stage] = run.status
        if run.status not in {"passed", "failed", "test_error"}:
            return {**result, "status": "failed", "error": "SANDBOX_" + run.status.upper()}
        if run.status != "test_error":
            result["tests_executed"] = True
        if stage == "baseline":
            if run.status == "failed":
                continue
            if run.status == "passed":
                return {
                    **result,
                    "feedback": "Regression already passes on original code. Test the reported bug.",
                }
        elif run.status == "passed":
            continue
        reason = f"{stage} {run.status}. Untrusted pytest output: {run.output}"
        return {**result, "feedback": reason}
    return result
