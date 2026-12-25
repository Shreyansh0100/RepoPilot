"""Local single-owner, read-only history endpoints for the future UI."""

import secrets
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.memory.config import MemoryConfig
from app.memory.store import Store

router = APIRouter(prefix="/history", tags=["history"])
auth = HTTPBearer(auto_error=False)


def authorize(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(auth)]) -> Store:
    cfg = MemoryConfig()
    token = cfg.token.get_secret_value() if cfg.token else ""
    if len(token) < 32:
        raise HTTPException(404, "History disabled")
    if not credentials or not secrets.compare_digest(
        token.encode(), credentials.credentials.encode()
    ):
        raise HTTPException(401, "Unauthorized", headers={"WWW-Authenticate": "Bearer"})
    return Store(cfg)


@router.get("/runs")
def runs(
    store: Annotated[Store, Depends(authorize)],
    limit: int = Query(10, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    return store.recent(limit, offset)


@router.get("/runs/{run_id}")
def detail(run_id: UUID, store: Annotated[Store, Depends(authorize)]):
    return store.detail(run_id)


@router.get("/health")
def health(store: Annotated[Store, Depends(authorize)]):
    return store.health()
