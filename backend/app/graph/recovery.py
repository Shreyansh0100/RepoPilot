"""Run-local repair decisions. Do not route using free-form model or pytest text."""

import hashlib
import json
import re
from collections import Counter

from app.graph.state import WorkflowState

PATH = re.compile(r"(?<![\w./-])(?:[\w-]+/)*[\w-]+\.pyi?\b")


def signature(proposal):
    # A different explanation or edit ordering does not make a new candidate.
    edits = sorted((e["source_id"], e["before"], e["after"]) for e in proposal["edits"])
    return hashlib.sha256(json.dumps(edits, ensure_ascii=True).encode()).hexdigest()


def classify(agent, update):
    if update.get("status") == "failed":
        return update.get("error", "failure"), "stop"
    if update.get("status") == "insufficient_evidence":
        return "unsupported_evidence", "stop"
    if not update.get("feedback"):
        return "ok", "continue"
    if agent == "reviewer":
        return "review_rejected", "solution"
    if agent != "testing":
        return "unsupported_evidence", "stop"
    execution = update.get("execution", {})
    baseline = execution.get("baseline")
    if baseline == "passed":
        return "weak_regression", "testing"
    if baseline == "test_error" or (not baseline and update.get("tests")):
        return "invalid_regression", "testing"
    if execution.get("candidate") in {"failed", "test_error"}:
        return "candidate_failed", "solution"
    if execution.get("suite") in {"failed", "test_error"}:
        return "suite_failed", "solution"
    return "invalid_patch", "solution"


def observe(state, update, agent, elapsed_ms, limit, repo, sandbox):
    """Append a bounded decision record without prompts, source text or test output."""
    report = dict(state.get("assessment", {}))
    events = list(report.get("events", []))
    attempts = update.get("attempts", state["attempts"])
    code, target = classify(agent, update)
    if agent == "repository" and "evidence" in update:
        evidence = update["evidence"]
        retrieved = {e["file_path"] for e in evidence}
        requested = set(PATH.findall(state["issue"])) & repo.files.keys()
        missing = requested - retrieved
        report["coverage"] = {
            "partial": bool(update.get("partial_index")),
            "repository_truncated": repo.truncated,
            "files_in_snapshot": len(repo.files),
            "files_in_evidence": len(retrieved),
            "requested_paths": len(requested),
            "missing_requested": len(missing),
        }
        if not evidence or missing or (repo.truncated and sandbox):
            code, target = "incomplete_evidence", "stop"
            update.update(
                status="insufficient_evidence",
                hint="Check repository limits and explicitly named source files before proceeding.",
            )
    if agent == "solution" and update.get("proposal"):
        current = signature(update["proposal"])
        prior = state.get("proposal_keys", [])
        if current in prior:
            code, target = "repeated_patch", "stop"
            update.update(status="needs_human_review", hint="An earlier patch was proposed again.")
        update["proposal_keys"] = [*prior, current]
    if agent == "testing" and code == "ok":
        # A successful test-only retry must clear the previous failure before supervision.
        update["feedback"] = ""
    if target in {"testing", "solution"}:
        used = report.get("repairs", 0)
        if used >= limit:
            target = "stop"
            update.update(status="needs_human_review", hint="Shared repair budget exhausted.")
        else:
            report["repairs"] = used + 1
        if agent == "testing" and code in {
            "candidate_failed",
            "suite_failed",
            "invalid_regression",
        }:
            update["feedback"] = {
                "candidate_failed": "The proposed change failed the pinned regression. Correct the implementation.",
                "suite_failed": "An existing test failed. Preserve existing behavior as well as the requested fix.",
                "invalid_regression": "Write a valid, standalone pytest regression with correct imports and assertions.",
            }[code]
    if target == "stop" and not update.get("status"):
        update["status"] = "needs_human_review"
    events.append(
        {
            "agent": agent,
            "attempt": attempts,
            "reason": code,
            "next": target,
            "ms": round(elapsed_ms, 2),
        }
    )
    report["events"] = events
    update["assessment"] = report
    update["retry_target"] = target if target in {"testing", "solution"} else ""


def finish(result: WorkflowState, elapsed_ms: float):
    report = result["assessment"]
    events = report["events"]
    execution = result.get("execution", {})
    accepted = result.get("acceptance")
    passed = (
        result.get("tests_executed", False)
        and execution.get("baseline") == "failed"
        and execution.get("candidate") == "passed"
        and execution.get("suite", "passed") == "passed"
    )
    if result["status"] != "proposal_ready":
        verdict = "blocked"
    elif not passed:
        verdict = "unexecuted"
    elif accepted == {"baseline": "failed", "candidate": "passed"}:
        verdict = "acceptance_passed"
    elif accepted is not None:
        verdict = "blocked"
    else:
        verdict = "regression_passed"
    usage = result.get("usage") or {}
    report.update(
        verdict=verdict,
        elapsed_ms=round(elapsed_ms, 2),
        decisions=dict(Counter(e["reason"] for e in events if e["reason"] != "ok")),
        usage={
            key: usage.get(key)
            for key in (
                "requests",
                "input_tokens",
                "output_tokens",
                "cached_tokens",
                "missing_usage",
                "estimated_usd",
            )
        },
    )
    result.pop("proposal_keys", None)
    result.pop("retry_target", None)
