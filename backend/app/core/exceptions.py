from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class RepoPilotError(Exception):
    code = "INTERNAL_ERROR"
    status = 500
    public_message = "An internal error occurred"


# from here subclasses


class ConfigurationError(RepoPilotError):
    code = "CONFIGURATION_ERROR"
    status = 503
    public_message = "Service configuration is incomplete"


class ResourceNotFound(RepoPilotError):
    code = "RESOURCE_NOT_FOUND"
    status = 404
    public_message = "Requested resource was not found"


class ValidationError(RepoPilotError):
    code = "VALIDATION_ERROR"
    status = 422
    public_message = "Invalid input"


class ExternalServiceError(RepoPilotError):
    code = "EXTERNAL_SERVICE_ERROR"
    status = 502
    public_message = "Model provider request failed"


def register_handlers(app: FastAPI) -> None:
    @app.exception_handler(RepoPilotError)
    async def handle(request: Request, exc: RepoPilotError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status,
            content={"error": {"code": exc.code, "message": exc.public_message}},
        )
