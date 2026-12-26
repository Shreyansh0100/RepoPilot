"""Check candidate replacements against original blobs. Optionally validate inside Docker."""

import ast
from collections import defaultdict
from difflib import unified_diff

from app.agents.common import request
from app.graph.state import TestPlan, WorkflowState
from app.llm.base import ModelProvider
from app.repository.index import RepositoryIndex
from app.sandbox.docker import DockerRunner
from app.sandbox.execution import editable_source, validate


def prepare(state: WorkflowState, repo: RepositoryIndex) -> tuple[str, dict[str, str]]:
    patched: dict[str, str] = {}
    sources = {e["id"]: e for e in state["evidence"]}
    edits: dict[str, list[tuple[int, int, str]]] = defaultdict(list)
    originals: dict[str, str] = {}
    for edit in state["proposal"]["edits"]:
        source_id = edit["source_id"]
        if state.get("scope_check") and source_id != 1:
            raise ValueError("Only the selected range in source 1 is editable.")
        if source_id not in state["finding"]["citations"]:
            raise ValueError("Use a cited source ID.")
        source = sources[source_id]
        path = source["file_path"]
        before, after = edit["before"], edit["after"]
        if path not in originals:
            originals[path] = repo.read(path)
        text = originals[path]
        at = text.find(before)
        if (
            not before.strip()
            or before not in source["content"]
            or at < 0
            or text.find(before, at + 1) >= 0
            or before == after
            or "\x00" in after
        ):
            raise ValueError("Use a unique exact nonblank match and a distinct replacement.")
        edits[path].append((at, at + len(before), after))
    result: list[str] = []
    for path, changes in edits.items():
        original = new = originals[path]
        limit = len(original)
        for start, end, replacement in sorted(changes, reverse=True):
            if end > limit:
                raise ValueError("Edits overlap.")
            new = new[:start] + replacement + new[end:]
            limit = start
        if path.endswith((".py", ".pyi")):
            ast.parse(new)
        patched[path] = new
        result.extend(
            unified_diff(
                original.splitlines(),
                new.splitlines(),
                fromfile="a/" + path,
                tofile="b/" + path,
                lineterm="",
                n=0,
            )
        )
    diff = "\n".join(result)
    if not diff or len(diff) > 16000:
        raise ValueError("Provide a smaller visible change.")
    return diff, patched


def preview(state: WorkflowState, repo: RepositoryIndex) -> str:
    return prepare(state, repo)[0]


async def check(
    state: WorkflowState,
    provider: ModelProvider,
    repo: RepositoryIndex,
    runner: DockerRunner | None = None,
) -> WorkflowState:
    if runner is not None:
        allowed = {
            e["id"]
            for e in state["evidence"]
            if editable_source(e["file_path"]) and e["id"] in state["finding"]["citations"]
        }
        if any(edit["source_id"] not in allowed for edit in state["proposal"]["edits"]):
            return {
                "feedback": (
                    "Resubmit the complete implementation-only patch. Remove test and configuration "
                    "edits. The testing agent supplies a separate regression. Allowed source IDs: "
                    + str(sorted(allowed))
                )
            }
    try:
        diff, patched = prepare(state, repo)
    except (SyntaxError, RecursionError):
        return {"feedback": "Proposed Python failed parsing. Correct the syntax."}
    except ValueError as exc:
        return {"feedback": str(exc)}
    tests = state.get("verified_test") or await request(
        provider,
        state,
        TestPlan,
        (
            "Use tests named test_* and import the module under test, dropping a leading src/ from import paths. Write a standalone pytest regression as raw Python, no fences, importing from root or src. "
            "Assert behavior that fails before and passes after the fix. No fixtures, network, or external packages."
            if runner
            else "Design regression and edge cases. Supply a concrete regression test in the target language as text."
        ),
        "finding",
        "evidence",
        "proposal",
        "repair_history",
        *(("tests",) if state.get("retry_target") == "testing" else ()),
    )
    update: WorkflowState = {"diff": diff, "tests": tests}
    if runner:
        update.update(await validate(repo, patched, tests["regression_test"], runner))
        if update.get("execution", {}).get("baseline") == "failed":
            update["verified_test"] = tests
    return update
