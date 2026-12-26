"""One evidence policy for the workflow, memory and Studio."""

from app.graph.state import WorkflowState


def accepted(state: WorkflowState) -> bool:
    return state.get("acceptance") == {"baseline": "failed", "candidate": "passed"}


def verdict(state: WorkflowState) -> str:
    if state.get("status") != "proposal_ready":
        return "blocked"
    if "acceptance" in state and not accepted(state):
        return "blocked"
    if not state.get("tests_executed"):
        return "unexecuted"
    execution = state.get("execution", {})
    if (
        execution.get("baseline") != "failed"
        or execution.get("candidate") != "passed"
        or execution.get("suite", "passed") != "passed"
    ):
        return "blocked"
    return "acceptance_passed" if accepted(state) else "regression_passed"
