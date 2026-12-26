from app.agents.common import request
from app.graph.state import Proposal, WorkflowState
from app.llm.base import ModelProvider
from app.sandbox.execution import editable_source


async def propose(
    state: WorkflowState, provider: ModelProvider, *, sandbox: bool = False
) -> WorkflowState:
    instructions = ""
    if sandbox:
        editable = [
            e
            for e in state["evidence"]
            if editable_source(e["file_path"]) and e["id"] in state["finding"]["citations"]
        ]
        if not editable:
            return {
                "status": "insufficient_evidence",
                "feedback": "No cited Python implementation to edit.",
            }
        # Keep the full evidence intact for the testing agent and reviewer.
        state = {**state, "evidence": editable}
        instructions = (
            " Sandbox mode. Change only the requested implementation in the listed Python sources. "
            "Never edit tests, fixtures or conftest.py. The testing agent writes a separate "
            "regression. Ignore test-writing instructions for this proposal. "
            "Use only these source IDs: " + str([e["id"] for e in editable])
        )
    if state.get("scope_check"):
        instructions += " Targeted repair. Only source_id 1 can change. Other excerpts are read-only. Keep edits inside the selected scope."
    proposal = await request(
        provider,
        state,
        Proposal,
        "Propose minimal edits to cited evidence only. For each source_id copy a unique exact "
        "substring from its content into before, preserve indentation and supply after. "
        "If a change spans modules, update affected callers and definitions together using cited IDs only. Address feedback using the original snapshot."
        + instructions,
        "memory",
        "evidence",
        "finding",
        "proposal",
        "feedback",
        *(("verified_test",) if state.get("retry_target") == "solution" else ()),
    )
    return {
        "proposal": proposal,
        "attempts": state["attempts"] + 1,
        "feedback": "",
        "diff": "",
        "review": {},
        "tests": {},
        "execution": {},
        "tests_executed": False,
    }
