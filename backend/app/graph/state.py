"""One invocation owns one state. The provider and Git handle never enter the state."""

from typing import TypedDict

from pydantic import BaseModel, Field


class Plan(BaseModel):
    steps: list[str] = Field(min_length=1, max_length=6)
    query: str = Field(min_length=1, max_length=250)


class Finding(BaseModel):
    supported: bool
    diagnosis: str = Field(min_length=1, max_length=1200)
    citations: list[int] = Field(max_length=6)


class Edit(BaseModel):
    source_id: int
    before: str = Field(min_length=1, max_length=2000)
    after: str = Field(max_length=3000)


class Proposal(BaseModel):
    rationale: str = Field(min_length=1, max_length=1000)
    edits: list[Edit] = Field(min_length=1, max_length=8)


class TestPlan(BaseModel):
    cases: list[str] = Field(min_length=1, max_length=6)
    regression_test: str = Field(min_length=1, max_length=3000)


class Review(BaseModel):
    approved: bool
    feedback: str = Field(min_length=1, max_length=1200)


class WorkflowState(TypedDict, total=False):
    scope_check: dict
    alternative: dict
    location_quote: str
    issue: str
    commit: str
    plan: dict
    evidence: list[dict]
    investigation: dict
    retrieval: dict
    partial_index: bool
    finding: dict
    proposal: dict
    diff: str
    tests: dict
    review: dict
    feedback: str
    attempts: int
    repair_history: list[dict]
    trace: list[str]
    last: str
    route: str
    status: str
    tests_executed: bool
    error: str
    execution: dict[str, str]
    verified_test: dict
    run_id: str
    memory: list[dict]
    usage: dict
    hint: str
    assessment: dict
    retry_target: str
    proposal_keys: list[str]
    acceptance: dict
    verification: str
