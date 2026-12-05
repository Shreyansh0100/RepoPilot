import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.v1.router import router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_handlers
from app.core.logger import configure_logging


def create_app(settings: Settings | None = None) -> FastAPI:
    s = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configure_logging(s)
        app.state.ready = True
        logging.getLogger("repopilot").info("application_started")
        try:
            yield
        finally:
            app.state.ready = False
            logging.getLogger("repopilot").info("application_stopped")

    app = FastAPI(title=s.app_name, version=s.app_version, lifespan=lifespan)
    app.state.settings = s
    app.include_router(router, prefix=s.api_v1_prefix)
    register_handlers(app)

    @app.get("/")
    def root() -> dict[str, str]:
        return {"name": s.app_name, "version": s.app_version, "message": "Welcome to RepoPilot API"}

    return app


app = create_app()
