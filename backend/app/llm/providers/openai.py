from time import monotonic
from typing import TypeVar

from pydantic import BaseModel

from app.core.config import Settings
from app.core.exceptions import ExternalServiceError
from app.llm.meter import LiveError, Meter, elapsed
from app.llm.policy import require_paid
from app.llm.retry import retry_transient
from app.tools.registry import lookup_capability

T = TypeVar("T", bound=BaseModel)


class OpenAIProvider:
    def __init__(self, settings: Settings):
        require_paid(settings)
        from langchain_openai import ChatOpenAI

        self.meter = Meter(settings.llm_model, settings.llm_call_limit)
        self.model = ChatOpenAI(
            model=settings.llm_model,
            api_key=settings.openai_api_key,
            timeout=settings.llm_timeout,
            max_completion_tokens=settings.llm_max_output_tokens,
            max_retries=0,
            temperature=None if settings.llm_model.startswith("gpt-5") else 0,
            base_url="https://api.openai.com/v1",
        )

    async def structured(self, system: str, user: str, schema: type[T]) -> T:
        import openai

        runnable = self.model.with_structured_output(
            schema, method="function_calling", include_raw=True
        )

        async def attempt() -> T:
            row = self.meter.start(schema.__name__)
            start = monotonic()
            try:
                result = await runnable.ainvoke([("system", system), ("human", user)])
                self.meter.collect(row, getattr(result.get("raw"), "usage_metadata", None))
                if result.get("parsing_error") is not None or result.get("parsed") is None:
                    raise LiveError(
                        "INVALID_MODEL_OUTPUT",
                        "Structured response missing. Simplify the issue or increase the output token limit.",
                    )
                value = schema.model_validate(result["parsed"])
                row["status"] = "ok"
                return value
            except openai.RateLimitError as exc:
                row["status"] = "rate_limit"
                if exc.code == "insufficient_quota":
                    raise LiveError("QUOTA", "Check API billing and project limits.") from exc
                raise
            finally:
                row["latency_ms"] = elapsed(start)
                if row["status"] == "pending":
                    row["status"] = "error"

        try:
            return await retry_transient(
                attempt, (openai.APIConnectionError, openai.RateLimitError)
            )
        except LiveError:
            raise
        except openai.AuthenticationError as exc:
            raise LiveError("AUTH", "Check the API key and restart Studio.") from exc
        except (openai.PermissionDeniedError, openai.NotFoundError) as exc:
            raise LiveError("MODEL_ACCESS", "Check the model ID and project permissions.") from exc
        except openai.BadRequestError as exc:
            raise LiveError(
                "BAD_REQUEST", "Check model support for tool calls, temperature and output length."
            ) from exc
        except openai.RateLimitError as exc:
            raise LiveError(
                "RATE_LIMIT", "Wait before retrying. Check your project limits."
            ) from exc
        except openai.APIConnectionError as exc:
            raise LiveError("CONNECTION", "Check the internet connection and timeout.") from exc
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
