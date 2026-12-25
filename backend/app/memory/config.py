import os
import secrets
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
ENV = ROOT / ".env.phase7"


class MemoryConfig(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV, env_prefix="RP7_", extra="ignore")
    database_url: SecretStr | None = None
    redis_url: SecretStr | None = None
    token: SecretStr | None = None


def initialize() -> bool:
    db, key = secrets.token_hex(24), secrets.token_hex(24)
    try:
        fd = os.open(ENV, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w") as f:
        f.write(
            f"RP7_DB_PASSWORD={db}\nRP7_CACHE_PASSWORD={key}\n"
            f"RP7_DATABASE_URL=postgresql://repopilot:{db}@127.0.0.1:55432/repopilot\n"
            f"RP7_REDIS_URL=redis://:{key}@127.0.0.1:56379/0\n"
            f"RP7_TOKEN={secrets.token_hex(32)}\n"
        )
    return True
