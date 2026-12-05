from pydantic import BaseModel, Field


class SearchArgs(BaseModel):
    query: str = Field(min_length=1, max_length=200)


# Deliberately static: no filesystem, network or shell access in Phase 2.
CATALOG = {"health": "GET /api/v1/health", "readiness": "GET /api/v1/health/ready"}


def lookup_capability(query: str) -> str:
    args = SearchArgs(query=query)
    return CATALOG.get(args.query.lower(), "No matching capability")
