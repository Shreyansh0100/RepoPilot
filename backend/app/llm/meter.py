"""Per-workflow usage for structured chat requests only. No prompt content."""

from decimal import Decimal
from time import monotonic

from app.core.exceptions import RepoPilotError


class LiveError(RepoPilotError):
    status = 502

    def __init__(self, code: str, message: str):
        super().__init__(code)
        self.code = code
        self.public_message = message


# Standard USD per million tokens. Recheck pricing before relying on estimates.
PRICES = {
    "gpt-5.4-mini": ("0.75", "0.075", "4.50"),
    "gpt-5.4-mini-2026-03-17": ("0.75", "0.075", "4.50"),
    "gpt-4.1-mini": ("0.40", "0.10", "1.60"),
    "gpt-4.1-mini-2025-04-14": ("0.40", "0.10", "1.60"),
}


class Meter:
    def __init__(self, model: str, limit: int):
        self.model = model
        self.limit = limit
        self.stop_after_tokens = 0
        self.calls: list[dict] = []

    def start(self, name: str) -> dict:
        if len(self.calls) >= self.limit:
            raise LiveError(
                "CALL_LIMIT",
                "The structured request limit was reached. Review usage before retrying.",
            )
        if self.stop_after_tokens and self.calls:
            if any(not r["reported"] for r in self.calls):
                raise LiveError(
                    "USAGE_UNKNOWN", "Missing provider usage. Check budget before retrying."
                )
            if (
                sum(r["input_tokens"] + r["output_tokens"] for r in self.calls)
                >= self.stop_after_tokens
            ):
                raise LiveError("TOKEN_LIMIT", "Workflow token threshold reached.")
        row = {"stage": name, "reported": False, "status": "pending"}
        self.calls.append(row)
        return row

    def collect(self, row: dict, usage: dict | None) -> None:
        if not usage or "input_tokens" not in usage or "output_tokens" not in usage:
            return
        inp = usage["input_tokens"]
        cached = (usage.get("input_token_details") or {}).get("cache_read", 0) or 0
        row.update(
            reported=True,
            input_tokens=inp,
            output_tokens=usage["output_tokens"],
            cached_tokens=min(inp, max(0, cached)),
        )

    def report(self) -> dict:
        totals = {
            k: sum(r.get(k, 0) for r in self.calls)
            for k in ("input_tokens", "output_tokens", "cached_tokens", "latency_ms")
        }
        missing = sum(not r["reported"] for r in self.calls)
        cost = None
        if self.model in PRICES and self.calls and not missing:
            price, cache, output = map(Decimal, PRICES[self.model])
            cost = float(
                (
                    (totals["input_tokens"] - totals["cached_tokens"]) * price
                    + totals["cached_tokens"] * cache
                    + totals["output_tokens"] * output
                )
                / 1_000_000
            )
        return {
            "model": self.model,
            "provider": "gemini" if self.model.startswith("gemini-") else "openai",
            "requests": len(self.calls),
            "limit": self.limit,
            "missing_usage": missing,
            "estimated_usd": cost,
            "calls": self.calls,
            **totals,
        }


def elapsed(start: float) -> int:
    return round((monotonic() - start) * 1000)
