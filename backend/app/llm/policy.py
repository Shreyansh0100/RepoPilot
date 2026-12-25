"""Application-level gate for paid model and embedding clients."""
import os

from app.core.config import Settings
from app.core.exceptions import ConfigurationError


def enabled(settings: Settings) -> bool:
    return bool(
        os.getenv("REPOPILOT_ALLOW_PAID") == "1"
        and settings.openai_api_key
        and settings.openai_api_key.get_secret_value().strip()
    )


class ModelDisabled(ConfigurationError):
    code = "PAID_DISABLED"
    public_message = "Paid access requires REPOPILOT_ALLOW_PAID=1 and a configured API key."


def require_paid(settings: Settings) -> None:
    if not enabled(settings):
        raise ModelDisabled()
