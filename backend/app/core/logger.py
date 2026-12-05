import json
import logging
from datetime import UTC, datetime

from app.core.config import Settings


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(
            {
                "event": record.getMessage(),
                "level": record.levelname.lower(),
                "timestamp": datetime.now(UTC).isoformat(),
                "service": "RepoPilot",
                "logger": record.name,
            }
        )


def configure_logging(settings: Settings) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(
        JsonFormatter()
        if settings.environment == "production"
        else logging.Formatter("%(levelname)s %(name)s %(message)s")
    )
    logger = logging.getLogger("repopilot")
    logger.handlers = [handler]
    logger.setLevel(settings.log_level)
    logger.propagate = False
