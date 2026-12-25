from app.agents.common import request
from app.graph.state import Review, WorkflowState
from app.llm.base import ModelProvider


async def review(state: WorkflowState, provider: ModelProvider) -> WorkflowState:
    verdict = await request(
        provider,
        state,
        Review,
        "Independently review correctness, scope, safety and regression coverage. "
        "Reject unsupported assumptions and give actionable feedback. Use execution results if present. Without them tests are unexecuted.",
        "finding",
        "evidence",
        "proposal",
        "tests",
        "execution",
    )
    return {"review": verdict, "feedback": "" if verdict["approved"] else verdict["feedback"]}
