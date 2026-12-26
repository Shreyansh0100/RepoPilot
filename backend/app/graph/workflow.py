"""Bounded LangGraph orchestration for a single pinned repository."""

import asyncio
from collections.abc import Callable
from time import monotonic
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError as SchemaError

from app.agents import (
    investigator,
    planner,
    repository_agent,
    reviewer,
    solution_agent,
    supervisor,
    testing_agent,
)
from app.core.exceptions import RepoPilotError, ValidationError
from app.graph.state import WorkflowState
from app.graph.verification import accepted, verdict
from app.llm.base import ModelProvider
from app.llm.resume import Resume
from app.memory.store import Store
from app.rag.retriever import Retriever
from app.repository.index import RepositoryIndex
from app.sandbox.docker import DockerRunner


def build_workflow(
    repo: RepositoryIndex,
    provider: ModelProvider,
    max_repairs: int = 2,
    budget: int = 8000,
    runner: DockerRunner | None = None,
    store: Store | None = None,
    run_id: UUID | None = None,
    notify: Callable[[dict], None] | None = None,
    search_options: dict | None = None,
    recovery: bool = False,
):
    if not 0 <= max_repairs <= 3 or budget < 1:
        raise ValidationError()
    graph = StateGraph(WorkflowState)

    def control(state: WorkflowState) -> WorkflowState:
        if recovery and state["status"] == "running" and state.get("retry_target"):
            return {"route": state["retry_target"]}
        return supervisor.supervise(state, max_repairs)

    def route(state: WorkflowState) -> str:
        return state["route"]

    async def retrieve(state: WorkflowState) -> WorkflowState:
        if search_options is not None:
            from app.rag.workspace import gather

            return await asyncio.to_thread(
                gather, repo, state, min(budget, 16000), **search_options
            )
        index = await asyncio.to_thread(Retriever, repo)
        return await asyncio.to_thread(repository_agent.retrieve, state, index, min(budget, 16000))

    async def test(state: WorkflowState) -> WorkflowState:
        return await testing_agent.check(state, provider, repo, runner)

    def wrap(name, action):
        async def node(state: WorkflowState) -> WorkflowState:
            start = monotonic()
            if notify:
                notify({"type": "start", "agent": name})
            update: WorkflowState
            try:
                update = await action(state)
            except RepoPilotError as exc:
                update = {"status": "failed", "error": exc.code, "hint": exc.public_message}
            except SchemaError:
                update = {"status": "failed", "error": "INVALID_MODEL_OUTPUT"}
            if recovery:
                from app.graph.recovery import observe

                observe(
                    state,
                    update,
                    name,
                    (monotonic() - start) * 1000,
                    max_repairs,
                    repo,
                    runner is not None,
                )
            if name in {"testing", "reviewer"} and update.get("feedback"):
                update["repair_history"] = [
                    *state["repair_history"],
                    {"agent": name, "attempt": state["attempts"], "reason": update["feedback"]},
                ]
            update["last"] = name
            update["trace"] = [*state["trace"], name]
            if store and run_id:
                combined: WorkflowState = {**state, **update}
                await asyncio.to_thread(store.event, run_id, name, combined)
            if notify:
                notify(
                    {
                        "type": "step",
                        "agent": name,
                        "ms": round((monotonic() - start) * 1000, 1),
                        "outcome": "error"
                        if update.get("status") == "failed"
                        else "repair"
                        if update.get("feedback")
                        else "ok",
                    }
                )
            return update

        return node

    workers = {
        "planner": lambda s: planner.plan(s, provider),
        "repository": retrieve,
        "investigator": lambda s: investigator.investigate(s, provider),
        "solution": lambda s: solution_agent.propose(s, provider, sandbox=runner is not None),
        "testing": test,
        "reviewer": lambda s: reviewer.review(s, provider),
    }
    graph.add_node("supervisor", control)
    graph.add_edge(START, "supervisor")
    for name, action in workers.items():
        graph.add_node(name, wrap(name, action))
        graph.add_edge(name, "supervisor")
    graph.add_conditional_edges("supervisor", route, {**{k: k for k in workers}, "end": END})
    return graph.compile()


async def run_workflow(
    repo: RepositoryIndex,
    issue: str,
    provider: ModelProvider,
    max_repairs: int = 2,
    budget: int = 8000,
    runner: DockerRunner | None = None,
    *,
    store: Store | None = None,
    scope: str = "",
    notify: Callable[[dict], None] | None = None,
    search_options: dict | None = None,
    final_check=None,
    recovery: bool = False,
) -> WorkflowState:
    if not issue.strip() or len(issue) > 500:
        raise ValidationError()
    if not 0 <= max_repairs <= 3 or budget < 1 or (store and not scope):
        raise ValidationError()
    started = monotonic()
    initial: WorkflowState = {
        "issue": issue,
        "commit": repo.commit,
        "trace": [],
        "repair_history": [],
        "attempts": 0,
        "status": "running",
        "feedback": "",
        "tests_executed": False,
    }
    run_id = None
    if store:
        lessons = await asyncio.to_thread(store.recall, scope, issue)
        for lesson in lessons:
            lesson["paths"] = [p for p in lesson["paths"] if p in repo.files]
        initial["memory"] = [lesson for lesson in lessons if lesson["paths"]]
        run_id = await asyncio.to_thread(
            store.begin, scope, repo.commit, runner is not None, len(initial["memory"])
        )
        initial["run_id"] = str(run_id)
    try:
        graph = build_workflow(
            repo,
            provider,
            max_repairs,
            budget,
            runner,
            store,
            run_id,
            notify,
            search_options,
            recovery,
        )
        result = await graph.ainvoke(initial, config={"recursion_limit": 40})
        if final_check and result["status"] == "proposal_ready":
            await final_check(result)
            if not accepted(result):
                result.update(status="needs_human_review", hint="Independent acceptance failed.")
                if recovery:
                    result["assessment"]["acceptance_failed"] = True
        result["verification"] = verdict(result)
        if result["status"] == "proposal_ready" and result["verification"] == "blocked":
            result.update(status="needs_human_review", hint="Inconsistent verification evidence.")
    except (Exception, asyncio.CancelledError):
        if store and run_id:
            await asyncio.to_thread(
                store.finish, run_id, {"status": "interrupted", "error": "INTERRUPTED"}
            )
        raise
    if isinstance(provider, Resume):
        provider.finish(result)
    if store and run_id:
        await asyncio.to_thread(store.finish, run_id, result)
    meter = getattr(provider, "meter", None)
    if meter is not None:
        result["usage"] = meter.report()
    if recovery:
        from app.graph.recovery import finish

        finish(result, (monotonic() - started) * 1000)
    return result
