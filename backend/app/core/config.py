from functools import lru_cache
from pathlib import Path

# restrict allower values
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):  # we creqte a setting class that inherits basesetting
    # to get .env path
    model_config = SettingsConfigDict(
        env_file=tuple(
            Path(__file__).resolve().parents[2] / name for name in (".env", ".env.openai")
        ), extra="ignore"
    )

    app_name: str = "RepoPilot"
    app_version: str = "0.1.0"
    # restricting env variables
    environment: Literal["development", "testing", "staging", "production"] = "development"
    debug: bool = False
    host: str = "127.0.0.1"
    port: int = Field(8000, ge=1, le=65535)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    api_v1_prefix: str = "/api/v1"
    openai_api_key: SecretStr | None = None
    llm_model: str = "gpt-5.4-mini"
    llm_call_limit: int = Field(10, ge=1, le=30)
    llm_timeout: float = Field(30, gt=0)
    llm_max_output_tokens: int = Field(1024, gt=0)
    llm_context_budget: int = Field(8000, gt=0)


@lru_cache
def get_settings() -> Settings:
    return Settings()
