"""Run concurrent in-process Studio requests with the scripted demo only."""

import asyncio
import json
import secrets
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import httpx

from app.studio.server import create_studio


async def exercise():
    with TemporaryDirectory() as folder:
        token = secrets.token_urlsafe(32)
        app = create_studio(Path(folder), token)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
            headers={"Authorization": "Bearer " + token},
        ) as client:
            start = perf_counter()
            replies = await asyncio.gather(
                *(client.post("/studio-api/run", json={"source": "demo"}) for _ in range(24))
            )
            counts = Counter(r.status_code for r in replies)
            if counts != {200: 1, 409: 23}:
                raise RuntimeError(f"Unexpected burst admission {counts}")
            first = next(r for r in replies if r.status_code == 200)
            if "proposal_ready" not in first.text:
                raise RuntimeError("Accepted workflow did not complete")
            recovery = await client.post("/studio-api/run", json={"source": "demo"})
            snapshot = (await client.get("/studio-api/metrics")).json()
            if "proposal_ready" not in recovery.text or snapshot["active"]:
                raise RuntimeError("Slot was not reusable")
            return {
                "mode": "scripted ASGI, single process",
                "burst": dict(counts),
                "recovery": "passed",
                "elapsed_ms": round((perf_counter() - start) * 1000),
                "timings": snapshot["operations"]["workflow_ms"],
            }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(exercise()), indent=2))
