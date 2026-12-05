from typing import TypeVar

from pydantic import BaseModel

from app.core.config import Settings
from app.core.exceptions import ConfigurationError, ExternalServiceError
from app.llm.retry import retry_transient
from app.tools.registry import lookup_capability

T = TypeVar("T", bound=BaseModel)


class OpenAIProvider:
    def __init__(self, settings: Settings):
        if not settings.openai_api_key or not settings.openai_api_key.get_secret_value():
            raise ConfigurationError()
        from langchain_openai import ChatOpenAI

        self.model = ChatOpenAI(
            model=settings.llm_model,
            api_key=settings.openai_api_key,
            timeout=settings.llm_timeout,
            max_tokens=settings.llm_max_output_tokens,
            max_retries=0,
            temperature=0,
        )

    async def structured(self, system: str, user: str, schema: type[T]) -> T:
        from openai import APIConnectionError, APITimeoutError, RateLimitError

        try:
            runnable = self.model.with_structured_output(schema, method="function_calling")
            result = await retry_transient(
                lambda: runnable.ainvoke([("system", system), ("human", user)]),
                (APIConnectionError, APITimeoutError, RateLimitError),
            )
            return schema.model_validate(result)
        except Exception as exc:
            raise ExternalServiceError() from exc

    async def tool_demo(self, user: str) -> str:
        from langchain_core.messages import HumanMessage, ToolMessage
        from langchain_core.tools import tool

        @tool
        def capability_lookup(query: str) -> str:
            """Look up a RepoPilot capability by name (health or readiness)."""
            return lookup_capability(query)

        messages = [HumanMessage(content=user)]
        try:
            response = await self.model.bind_tools([capability_lookup]).ainvoke(messages)
            if not response.tool_calls:
                return str(response.content)
            if len(response.tool_calls) > 4:
                raise ValueError("Tool limit exceeded")
            results = []
            for call in response.tool_calls:
                if call["name"] != "capability_lookup":
                    raise ValueError("Unknown tool")
                results.append(
                    ToolMessage(
                        content=capability_lookup.invoke(call["args"]), tool_call_id=call["id"]
                    )
                )
            final = await self.model.ainvoke([*messages, response, *results])
            return str(final.content)
        except Exception as exc:
            raise ExternalServiceError() from exc
