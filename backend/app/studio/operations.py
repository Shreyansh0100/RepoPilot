"""Process-local controls for a single operator. Event-loop ownership is required."""

import asyncio
import math
import os
from collections import Counter, deque
from contextvars import ContextVar
from time import monotonic

from app.core.exceptions import RepoPilotError
from app.llm.meter import LiveError
from app.memory.config import MemoryConfig
from app.memory.store import Store

CURRENT = ContextVar("studio_controls", default=None)
TRANSIENT = frozenset({"GEMINI_ERROR", "EXTERNAL_SERVICE_ERROR", "CONNECTION", "RATE_LIMIT"})


def setting(name, default, minimum, maximum):
    raw = os.getenv(name, str(default))
    if (
        not raw.isascii()
        or not raw.isdigit()
        or len(raw) > 10
        or not minimum <= int(raw) <= maximum
    ):
        raise ValueError(f"Invalid {name}. Expected {minimum} to {maximum}.")
    return int(raw)


class Circuit:
    """Count exhausted provider operations, never their internal retry attempts."""

    def __init__(self, clock=monotonic):
        self.clock = clock
        self.failures = 0
        self.until = 0.0
        self.probing = False
        self.rejections = 0

    def snapshot(self):
        wait = max(0, math.ceil(self.until - self.clock()))
        state = "open" if wait else "half_open" if self.until else "closed"
        return {
            "state": state,
            "retry_after_s": wait,
            "failures": self.failures,
            "rejections": self.rejections,
        }

    async def invoke(self, operation, timeout):
        if self.probing or self.clock() < self.until:
            self.rejections += 1
            raise LiveError("CIRCUIT_OPEN", "Provider temporarily unavailable. Retry later.")
        self.probing = bool(self.until)
        try:
            async with asyncio.timeout(timeout):
                result = await operation()
        except (TimeoutError, RepoPilotError) as exc:
            if isinstance(exc, TimeoutError) or exc.code in TRANSIENT:
                self.failures += 1
                if self.failures >= 3:
                    self.until = self.clock() + 60
            if isinstance(exc, TimeoutError):
                raise LiveError("STAGE_TIMEOUT", "Provider operation timed out.") from None
            raise
        else:
            self.until = self.failures = 0
            return result
        finally:
            self.probing = False


class Guarded:
    def __init__(self, provider, name, controls):
        self.provider = provider
        self.meter = provider.meter
        self.meter.stop_after_tokens = controls.tokens
        self.circuit = controls.circuits[name]
        self.timeout = controls.timeout
        self.controls = controls

    async def structured(self, system, user, schema):
        start = len(self.meter.calls)
        try:
            return await self.circuit.invoke(
                lambda: self.provider.structured(system, user, schema), self.timeout
            )
        finally:
            for row in self.meter.calls[start:]:
                self.controls.usage["attempts"] += 1
                if not row["reported"]:
                    self.controls.usage["unreported"] += 1
                else:
                    for key in ("input_tokens", "output_tokens", "cached_tokens"):
                        self.controls.usage[key] += row[key]


class Operations:
    def __init__(self):
        self.circuits = {key: Circuit() for key in ("openai", "gemini")}
        self.timeout = setting("RP13_PROVIDER_SECONDS", 240, 1, 300)
        self.tokens = setting("RP13_STOP_AFTER_TOKENS", 0, 0, 10000000)
        self.usage = Counter()
        self.samples = deque(maxlen=100)
        self.stages = {
            name: deque(maxlen=100)
            for name in ("planner", "repository", "investigator", "solution", "testing", "reviewer")
        }
        self.pending = None
        self.expires = 0
        self.last = None

    def record(self, item):
        self.samples.append(item["ms"])
        for step in item["steps"]:
            if step["agent"] in self.stages:
                self.stages[step["agent"]].append(step["ms"])

    def snapshot(self):
        ordered = sorted(self.samples)
        return {
            "providers": {name: circuit.snapshot() for name, circuit in self.circuits.items()},
            "usage": dict(self.usage),
            "agent_p95_ms": {
                name: sorted(values)[math.ceil(len(values) * 0.95) - 1]
                for name, values in self.stages.items()
                if values
            },
            "stop_after_tokens": self.tokens,
            "provider_seconds": self.timeout,
            "workflow_ms": {
                "samples": len(ordered),
                **{
                    f"p{p}": ordered[math.ceil(len(ordered) * p / 100) - 1] if ordered else None
                    for p in (50, 95, 99)
                },
            },
        }

    async def readiness(self):
        if monotonic() < self.expires:
            return self.last
        if self.pending is None or self.pending.done():
            self.pending = asyncio.create_task(self._refresh())
        try:
            async with asyncio.timeout(6):
                return await asyncio.shield(self.pending)
        except TimeoutError:
            return {"status": "not_ready", "reason": "probe_timeout"}

    async def _refresh(self):
        try:
            self.last = await asyncio.to_thread(probe_storage)
        except Exception:  # noqa: BLE001 - never return connection details
            self.last = {"status": "not_ready", "reason": "storage"}
        self.expires = monotonic() + 5
        return self.last


def probe_storage():
    config = MemoryConfig()
    if not config.database_url:
        return {"status": "not_ready", "reason": "storage_unconfigured"}
    store = Store(config)
    try:
        health = store.health()
    finally:
        if store.cache is not None:
            store.cache.close()
    if health.get("postgres") != "ready" or health.get("schema") != 1:
        return {"status": "not_ready", "reason": "schema_or_database"}
    return {
        "status": "ready" if health.get("redis") == "ready" else "degraded",
        "schema": 1,
        "redis": health["redis"],
    }
