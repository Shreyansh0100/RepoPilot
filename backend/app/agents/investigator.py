from app.agents.common import request
from app.graph.state import Finding, WorkflowState
from app.llm.base import ModelProvider


async def investigate(state: WorkflowState, provider: ModelProvider) -> WorkflowState:
    finding = await request(
        provider,
        state,
        Finding,
        "Diagnose the cause or identify what must change for a feature request. A missing requested capability counts as supported if the current implementation is visible. Cite supporting evidence IDs. Mark unsupported if insufficient.",
        "plan",
        "evidence",
        "partial_index",
    )
    ids = set(finding["citations"])
    if not finding["supported"] or not ids or not ids <= {e["id"] for e in state["evidence"]}:
        return {
            "status": "insufficient_evidence",
            "feedback": "Missing or invalid supporting evidence.",
        }
    return {"finding": finding}
