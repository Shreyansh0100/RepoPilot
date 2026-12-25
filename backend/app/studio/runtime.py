"""Single-process Studio limits, safe event summaries and stream ownership."""

import asyncio
import json
import logging
from collections import Counter, deque
from contextlib import suppress
from time import monotonic
from uuid import uuid4

from fastapi import HTTPException
from fastapi.responses import JSONResponse, StreamingResponse

from app.core.exceptions import RepoPilotError

MAX_BODY = 16384
RUN_TIMEOUT = 300
LOG = logging.getLogger("repopilot.studio")


class BodyLimit:
    """Bound both chunked and fixed-length JSON before FastAPI buffers it."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST":
            return await self.app(scope, receive, send)

        async def fail(code):
            await JSONResponse(
                {"detail": "Invalid or oversized request."},
                status_code=code,
                headers={"Cache-Control": "no-store"},
            )(scope, receive, send)

        headers = dict(scope["headers"])
        length = headers.get(b"content-length", b"0")
        if len(length) > 12 or not length.isdigit():
            return await fail(400)
        if int(length) > MAX_BODY:
            return await fail(413)
        if headers.get(b"content-type", b"").split(b";")[0].strip().lower() != b"application/json":
            return await fail(415)
        body = bytearray()
        try:
            async with asyncio.timeout(10):
                while True:
                    event = await receive()
                    if event["type"] == "http.disconnect":
                        return
                    if len(body) + len(event.get("body", b"")) > MAX_BODY:
                        return await fail(413)
                    body.extend(event.get("body", b""))
                    if not event.get("more_body", False):
                        break
        except TimeoutError:
            return await fail(408)
        delivered = False

        async def replay():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        return await self.app(scope, replay, send)


class Runtime:
    """All state transitions run on Studio's event loop."""

    def __init__(self):
        self.busy = False
        self.starts = deque()
        self.counts = Counter()
        self.recent = deque(maxlen=20)

    def snapshot(self):
        return {"active": self.busy, "counts": dict(self.counts), "recent": list(self.recent)}

    def admit(self):
        now = monotonic()
        while self.starts and self.starts[0] <= now - 60:
            self.starts.popleft()
        if self.busy:
            self.counts["busy"] += 1
            raise HTTPException(409, "Another workflow is active.")
        if len(self.starts) >= 12:
            self.counts["limited"] += 1
            raise HTTPException(
                429, "Run limit reached. Retry in one minute.", headers={"Retry-After": "60"}
            )
        self.starts.append(now)
        self.busy = True
        self.counts["started"] += 1

    def response(self, job, execute, local):
        self.admit()
        trace = uuid4().hex
        started = monotonic()
        steps = []
        queue = asyncio.Queue()  # Workflow event count is bounded by the graph repair budget.
        outcome = "cancelled"

        def push(event):
            nonlocal outcome
            if event["type"] == "step":
                steps.append({k: event[k] for k in ("agent", "ms", "outcome")})
            if event["type"] == "done":
                outcome = event["result"]["status"]
            queue.put_nowait(event)

        async def work():
            nonlocal outcome
            try:
                async with asyncio.timeout(RUN_TIMEOUT):
                    await execute(job, local, push)
            except TimeoutError:
                outcome = "timeout"
                push({"type": "error", "message": "Workflow timed out. Try a smaller repository."})
            except RepoPilotError as exc:
                outcome = "failed"
                push({"type": "error", "message": exc.public_message})
            except Exception:  # noqa: BLE001 - keep exception details off the stream
                outcome = "failed"
                push(
                    {"type": "error", "message": "Workflow stopped. Check Git and local services."}
                )
            finally:
                queue.put_nowait(None)

        async def stream():
            task = asyncio.create_task(work())
            try:
                while True:
                    try:
                        item = await asyncio.wait_for(queue.get(), 10)
                    except TimeoutError:
                        yield ": keep-alive\n\n"
                        continue
                    if item is None:
                        break
                    yield "data: " + json.dumps({**item, "trace_id": trace}) + "\n\n"
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

        runtime = self

        class OwnedStream(StreamingResponse):
            async def __call__(self, scope, receive, send):
                try:
                    await super().__call__(scope, receive, send)
                finally:
                    try:
                        await self.body_iterator.aclose()
                    finally:
                        runtime.busy = False
                        runtime.counts[outcome] += 1
                        item = {
                            "trace_id": trace,
                            "outcome": outcome,
                            "ms": round(1000 * (monotonic() - started)),
                            "steps": steps,
                        }
                        runtime.recent.appendleft(item)
                        LOG.info(
                            json.dumps(
                                {"event": "workflow_finished", **item}, separators=(",", ":")
                            )
                        )

        return OwnedStream(stream(), media_type="text/event-stream", headers={"X-Trace-ID": trace})
