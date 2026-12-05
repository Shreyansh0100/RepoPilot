from pydantic import BaseModel, Field


class InvestigationPlan(BaseModel):
    summary: str
    steps: list[str] = Field(min_length=1, max_length=10)
    assumptions: list[str] = Field(default_factory=list)
