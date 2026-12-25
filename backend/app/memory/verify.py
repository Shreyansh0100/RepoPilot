"""Exercise two fresh processes, persisted recall and a cache hit without an API key."""

import json
import subprocess
import sys
from uuid import UUID

from app.memory.config import MemoryConfig
from app.memory.store import Store


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def demo() -> dict:
    p = subprocess.run(
        [sys.executable, "-m", "app.graph.cli", "--demo", "--sandbox", "--persist"],
        capture_output=True,
        check=False,
        text=True,
        timeout=240,
    )
    if p.returncode:
        raise SystemExit(
            "Sandbox demo failed. Run uv run python -m app.graph.cli --demo --sandbox --persist to inspect."
        )
    result = json.loads(p.stdout)
    require(
        result["status"] == "proposal_ready"
        and result["tests_executed"]
        and result["execution"] == {"baseline": "failed", "candidate": "passed"},
        "Expected a verified repair.",
    )
    return result


def main() -> None:
    store = Store(MemoryConfig())
    require(store.health()["redis"] == "ready", "Redis unavailable")
    first = demo()
    second = demo()
    require(first["run_id"] != second["run_id"], "Run IDs must be unique")
    require(
        any(
            "math_ops.py" in item["paths"] and item["commit_sha"] == first["commit"]
            for item in second["memory"]
        ),
        "No matching memory recalled.",
    )
    key = UUID(second["run_id"])
    record = store.detail(key)
    require(
        record["recalled"] > 0 and [e["agent"] for e in record["events"]] == second["trace"],
        "Stored timeline does not match the workflow.",
    )
    require(store.detail(key)["cache"] == "hit", "Expected Redis cache hit.")
    print(
        json.dumps(
            {
                "run_id": str(key),
                "status": record["status"],
                "recalled": record["recalled"],
                "events": len(record["events"]),
                "cache": "hit",
                "execution": second["execution"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
