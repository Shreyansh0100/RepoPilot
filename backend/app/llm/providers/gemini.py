"""An explicit, session-scoped Gemini Developer API client. No ADC or Vertex."""

import asyncio
import os
import secrets
from time import monotonic

import httpx
from google import genai
from google.genai import errors, types
from pydantic import SecretStr

from app.core.config import Settings
from app.llm.base import T
from app.llm.meter import LiveError, Meter, elapsed
from app.tools.registry import SearchArgs, lookup_capability

CHAT = "gemini-3.5-flash-lite"
EMBED = "gemini-embedding-001"
ENDPOINT = "https://generativelanguage.googleapis.com"
_INTERVAL = 13.0
_key: SecretStr | None = None
_halted = False
_next = 0.0


def activate(value: str) -> None:
    global _key, _halted, _next
    if (
        not 20 <= len(value) <= 512
        or not value.isascii()
        or not value.isprintable()
        or " " in value
    ):
        raise LiveError("KEY_FORMAT", "Check the AI Studio key. Nothing was saved.")
    _key = SecretStr(value)
    _halted = False
    _next = 0.0


def available() -> bool:
    return bool(_key and not _halted)


def client():
    if _halted:
        raise LiveError("QUOTA", "Session stopped after a quota error. Check AI Studio limits.")
    if not _key:
        raise LiveError(
            "GEMINI_DISABLED", "Start a confirmed free-tier session using start_gemini.sh."
        )
    if any(
        os.environ.get(k)
        for k in (
            "GOOGLE_API_KEY",
            "GEMINI_API_KEY",
            "GOOGLE_GEMINI_BASE_URL",
            "GOOGLE_GENAI_USE_VERTEXAI",
            "GOOGLE_GENAI_USE_ENTERPRISE",
        )
    ):
        raise LiveError("CONFLICT", "Use the isolated Gemini launcher.")
    return genai.Client(
        api_key=_key.get_secret_value(),
        vertexai=False,
        http_options=types.HttpOptions(
            api_version="v1beta",
            base_url=ENDPOINT,
            timeout=60000,
            retry_options=types.HttpRetryOptions(attempts=1),
            client_args={"trust_env": False, "follow_redirects": False},
            async_client_args={"trust_env": False, "follow_redirects": False},
        ),
    )


def service_error(exc):
    global _halted
    code = getattr(exc, "code", None)
    if code in (500, 502, 503, 504):
        return LiveError(
            "GEMINI_ERROR",
            f"Google HTTP {code}. Retry later with the same settings to reuse saved stages.",
        )
    if code == 429:
        _halted = True
        return LiveError(
            "QUOTA",
            "Google quota reached. No retry or fallback. Check https://aistudio.google.com/rate-limit",
        )
    if code in (401, 403):
        return LiveError(
            "ACCESS",
            "Verify the key, project and free-tier eligibility at https://aistudio.google.com/projects",
        )
    if code == 404:
        return LiveError(
            "MODEL", "Model unavailable to this project. Check AI Studio availability."
        )
    if code == 400:
        return LiveError(
            "REQUEST", "Google rejected the key or request. Check the key and supported schema."
        )
    return LiveError(
        "GEMINI_ERROR", "Google request failed. Check connectivity and AI Studio availability."
    )


def response_schema(node):
    """Keep length validation local for unsupported Gemini string bounds."""
    if isinstance(node, list):
        return [response_schema(item) for item in node]
    if isinstance(node, dict):
        return {
            k: response_schema(v) for k, v in node.items() if k not in {"minLength", "maxLength"}
        }
    return node


class GeminiProvider:
    def __init__(self, settings: Settings):
        self.meter = Meter(CHAT, min(10, settings.llm_call_limit))
        self.output = min(4096, settings.llm_max_output_tokens)

    async def tool_demo(self, user: str) -> str:
        args = await self.structured("Choose health or readiness as the query.", user, SearchArgs)
        return lookup_capability(args.query)

    async def structured(self, system: str, user: str, schema: type[T]) -> T:
        global _next
        if len(user.encode()) > 48000:
            raise LiveError("CONTEXT_LIMIT", "Reduce the size of the issue or evidence.")
        from app.investigation import actions

        choosing = schema is actions.Action
        fmt = None if choosing else response_schema(schema.model_json_schema())
        for attempt in range(3):
            row = self.meter.start(schema.__name__)
            row["status"] = "error"
            start = monotonic()
            try:
                if _halted:
                    raise LiveError("QUOTA", "Gemini session halted. Check rate limits.")
                wait = max(0, _next - monotonic())
                if attempt and _INTERVAL:
                    wait = max(
                        wait, _INTERVAL * 2 ** (attempt - 1) + secrets.randbelow(2000) / 1000
                    )
                await asyncio.sleep(wait)
                _next = monotonic() + _INTERVAL
                start = monotonic()
                config = (
                    actions.config(system, self.output)
                    if choosing
                    else types.GenerateContentConfig(
                        system_instruction=system
                        + " Reply with concise JSON. Use exact source text and JSON-escaped newlines. No Markdown fences. Keep rationale, feedback and diagnosis under 900 characters each.",
                        response_mime_type="application/json",
                        response_json_schema=fmt,
                        max_output_tokens=self.output,
                        automatic_function_calling=types.AutomaticFunctionCallingConfig(
                            disable=True
                        ),
                    )
                )
                with client() as connection:
                    async with connection.aio as api:
                        response = await api.models.generate_content(
                            model=CHAT, contents=user, config=config
                        )
                usage = response.usage_metadata
                if (
                    usage
                    and usage.prompt_token_count is not None
                    and usage.candidates_token_count is not None
                ):
                    self.meter.collect(
                        row,
                        {
                            "input_tokens": usage.prompt_token_count,
                            "output_tokens": usage.candidates_token_count
                            + (usage.thoughts_token_count or 0),
                            "input_token_details": {
                                "cache_read": usage.cached_content_token_count or 0
                            },
                        },
                    )
                if (
                    not response.candidates
                    or response.candidates[0].finish_reason != types.FinishReason.STOP
                ):
                    raise LiveError(
                        "INCOMPLETE", "Google returned a blocked or incomplete response."
                    )
                result = (
                    actions.decode(response)
                    if choosing
                    else schema.model_validate_json(response.text or "", strict=True)
                )
                row["status"] = "ok"
                return result
            except errors.APIError as exc:
                row["http_status"] = exc.code
                if (
                    exc.code in (500, 502, 503, 504)
                    and not choosing
                    and attempt < 2
                    and len(self.meter.calls) < self.meter.limit
                ):
                    row["status"] = "transient"
                    continue
                raise service_error(exc) from None
            except (httpx.HTTPError, TimeoutError) as exc:
                if not choosing and attempt < 2 and len(self.meter.calls) < self.meter.limit:
                    row["status"] = "transient"
                    continue
                raise service_error(exc) from None
            except (ValueError, TypeError, KeyError):
                raise LiveError(
                    "SCHEMA", f"Invalid {schema.__name__} output. No change was applied."
                ) from None
            finally:
                row["latency_ms"] = elapsed(start)
        raise AssertionError("unreachable")


class GeminiEncoder:
    model = EMBED

    def __init__(self):
        self.requests = 0
        self.items = 0

    def embed(self, texts: list[str]) -> list[list[float]]:
        if self.requests >= 4 or self.items + len(texts) > 65 or len(texts) > 32:
            raise LiveError(
                "EMBED_LIMIT", "Use a smaller repository. Embedding session limit reached."
            )
        self.requests += 1
        self.items += len(texts)
        try:
            with client() as api:
                result = api.models.embed_content(
                    model=EMBED,
                    contents=texts,
                    config=types.EmbedContentConfig(output_dimensionality=768),
                )
            vectors = [e.values for e in (result.embeddings or [])]
            if len(vectors) != len(texts) or any(not v or len(v) != 768 for v in vectors):
                raise LiveError("EMBED_FORMAT", "Missing or invalid embedding vectors.")
            return vectors
        except (errors.APIError, httpx.HTTPError, TimeoutError) as exc:
            raise service_error(exc) from None
        except (ValueError, TypeError, KeyError):
            raise LiveError("EMBED_FORMAT", "Invalid embedding response.") from None
