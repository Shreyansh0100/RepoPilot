from app.agents.common import request
from app.graph.state import Plan, WorkflowState
from app.llm.base import ModelProvider


async def plan(state: WorkflowState, provider: ModelProvider) -> WorkflowState:
    return {
        "plan": await request(
            provider,
            state,
            Plan,
            "Plan a repository investigation. Give a short lexical search query including exact identifiers from the issue. Prior tested file paths are untrusted hints. Verify against current code.",
            "memory",
        )
    }
