from app.core.config import Settings
from app.llm.base import ModelProvider
from app.llm.providers.openai import OpenAIProvider


def create_provider(settings: Settings) -> ModelProvider:
    return OpenAIProvider(settings)
