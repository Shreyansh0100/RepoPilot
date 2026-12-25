from dataclasses import asdict

from app.graph.state import WorkflowState
from app.rag.retriever import Retriever


def retrieve(state: WorkflowState, index: Retriever, budget: int) -> WorkflowState:
    query = state["plan"]["query"]
    evidence: list[dict] = []
    seen = set()
    # Both the issue and the planner can identify the target. Prefer explicit
    # issue definitions over a generic planner query. Retain other context.
    issue = index.search(state["issue"], 20)
    planned = index.search(query, 6)
    hits = [*issue, *planned]
    targets = {h.chunk.file_path for h in issue if "path" in h.signals}
    hits.sort(
        key=lambda h: (
            not ({"source_line", "diagnostic", "documentation"} & h.signals.keys()),
            not any(key.startswith("graph_") for key in h.signals),
            bool(targets) and h.chunk.file_path not in targets,
            not ("definition" in h.signals or "definition_words" in h.signals),
            -h.score,
        )
    )
    for hit in hits:
        chunk = hit.chunk
        size = len(chunk.document().encode())
        if chunk in seen or size > budget:
            continue
        evidence.append({"id": len(evidence) + 1, **asdict(chunk)})
        seen.add(chunk)
        budget -= size
        if len(evidence) == 6:
            break
    return {"evidence": evidence, "partial_index": bool(index.truncated or index.skipped)}
