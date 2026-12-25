import os

from app.core.config import Settings
from app.llm.base import ModelProvider
from app.llm.meter import LiveError
from app.llm.providers.openai import OpenAIProvider


def selected(provider: str | None = None) -> str:
    name = provider or os.getenv("REPOPILOT_PROVIDER", "openai")
    if name not in ("gemini", "openai"):
        raise LiveError("PROVIDER", "Choose gemini or openai.")
    return name


def create_provider(settings: Settings, provider: str | None = None) -> ModelProvider:
    if selected(provider) == "gemini":
        from app.llm.providers.gemini import GeminiProvider

        return GeminiProvider(settings)
    return OpenAIProvider(settings)


def create_encoder(settings: Settings):
    if selected() == "gemini":
        from app.llm.providers.gemini import GeminiEncoder

        return GeminiEncoder()
    from app.rag.embeddings import OpenAIEncoder

    return OpenAIEncoder(settings)
