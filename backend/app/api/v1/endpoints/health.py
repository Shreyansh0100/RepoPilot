from datetime import UTC, datetime

from fastapi import APIRouter, Request, Response

from app.schemas.common import HealthResponse

router = APIRouter(prefix="/health", tags=["health"])


@router.get("", response_model=HealthResponse)
@router.get("/live", response_model=HealthResponse)
def health(request: Request) -> HealthResponse:
    s = request.app.state.settings
    return HealthResponse(
        status="healthy",
        service=s.app_name,
        version=s.app_version,
        environment=s.environment,
        timestamp=datetime.now(UTC),
    )


@router.get("/ready", response_model=HealthResponse)
def ready(request: Request, response: Response) -> HealthResponse:
    result = health(request)
    if not getattr(request.app.state, "ready", False):
        response.status_code = 503
        result.status = "not_ready"
    return result
