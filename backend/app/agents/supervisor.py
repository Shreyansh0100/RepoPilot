from app.graph.state import WorkflowState


def supervise(state: WorkflowState, max_repairs: int) -> WorkflowState:
    last = state.get("last", "start")
    if state["status"] != "running":
        return {"route": "end"}
    if last == "repository" and not state.get("investigation") and not state["evidence"]:
        return {"status": "insufficient_evidence", "route": "end"}
    if last in {"testing", "reviewer"} and state["feedback"]:
        if state["attempts"] > max_repairs:
            return {"status": "needs_human_review", "route": "end"}
        return {"route": "solution"}
    if last == "reviewer":
        return {"status": "proposal_ready", "route": "end"}
    sequence = {
        "start": "planner",
        "planner": "repository",
        "repository": "investigator",
        "investigator": "solution",
        "solution": "testing",
        "testing": "reviewer",
    }
    return {"route": sequence[last]}
