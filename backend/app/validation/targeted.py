"""Ten small synthetic Python repairs. Only the local Docker sandbox executes model patches."""

import asyncio
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

from app.agents.testing_agent import prepare
from app.core.config import get_settings
from app.graph.workflow import run_workflow
from app.investigation.target import Target
from app.llm.providers.gemini import GeminiProvider
from app.sandbox.docker import DockerRunner
from app.sandbox.execution import validate
from app.validation.gemini import confirm

CASES = [
    (
        "active(now, expiry)",
        "now <= expiry",
        "Sessions must expire at the exact expiry time.",
        "active(2,2) is False and active(1,2) is True and not active(3,2)",
    ),
    (
        "pages(n, size)",
        "n // size",
        "Count partially filled pages too. Size is positive.",
        "pages(5,2)==3 and pages(0,2)==0 and pages(6,2)==3",
    ),
    (
        "clamp(x, low, high)",
        "max(low, x)",
        "Clamp to both inclusive bounds.",
        "clamp(9,1,4)==4 and clamp(0,1,4)==1 and clamp(2,1,4)==2",
    ),
    (
        "balance(value, delta)",
        "value + abs(delta)",
        "Apply signed adjustments including withdrawals.",
        "balance(10,-3)==7 and balance(10,2)==12",
    ),
    (
        "mean(values)",
        "sum(values) / len(values)",
        "Mean of empty list should be zero. Preserve fractions.",
        "mean([])==0 and mean([1,2])==1.5",
    ),
    (
        "enabled(value)",
        "bool(value)",
        "Only the strings true, yes and 1 should enable. Ignore whitespace and case.",
        "not enabled('false') and enabled(' YES ') and enabled('1') and enabled('True') and not enabled('2')",
    ),
    (
        "dedup(values)",
        "sorted(set(values))",
        "Remove duplicates preserving first occurrence of each integer.",
        "dedup([2,1,2,3])==[2,1,3] and dedup([])==[]",
    ),
    (
        "lookup(data, key, default)",
        "data.get(key) or default",
        "Preserve falsy values for existing dictionary keys.",
        "lookup({'a':0},'a',9)==0 and lookup({},'a',9)==9 and lookup({'a':None},'a',9) is None",
    ),
    (
        "backoff(attempt, cap)",
        "2 ** attempt",
        "Cap exponential backoff at cap. Attempts start at zero.",
        "backoff(5,10)==10 and backoff(0,10)==1 and backoff(2,10)==4",
    ),
    (
        "key_for(user, tenant)",
        "user",
        "Return a tuple of tenant then user to prevent cross-tenant collisions.",
        "key_for('a','x')==('x','a') and key_for('a','x')!=key_for('a','y')",
    ),
]


def fixture(i):
    signature, expr, issue, assertion = CASES[i - 1]
    name = signature.split("(")[0]
    text = f"def {signature}:\n    return {expr}\n"
    test = f"from subject import {name}\n\ndef test_expected_behavior():\n    assert {assertion}\n"
    repo = SimpleNamespace(
        files={"subject.py": SimpleNamespace(path="subject.py", size=len(text))},
        commit=hashlib.sha256(text.encode()).hexdigest(),
        truncated=False,
        read={"subject.py": text}.__getitem__,
        prefetch=lambda _: None,
    )
    return repo, issue, Target(path="subject.py", selection=name), test


async def main():
    ids = [int(n) for n in sys.argv[1:]] or list(range(1, 11))
    assert all(1 <= n <= 10 for n in ids)
    folder = Path("storage/targeted")
    folder.mkdir(parents=True, exist_ok=True)
    confirm()
    runner = DockerRunner()
    for i in ids:
        dest = folder / f"first-{i}.json"
        if dest.exists():
            continue
        repo, issue, target, test = fixture(i)
        print(i, issue, flush=True)
        provider = GeminiProvider(get_settings())
        provider.meter.limit = min(provider.meter.limit, 10)
        provider.meter.stop_after_tokens = 24000
        dest.write_text('{"passed":false,"status":"interrupted"}')
        r = await run_workflow(
            repo, issue, provider, runner=runner, search_options={"target": target}
        )
        report = {
            "status": r["status"],
            "diff": r.get("diff"),
            "error": r.get("error"),
            "usage": r.get("usage"),
            "passed": False,
        }
        if r["status"] == "proposal_ready":
            outcome = await validate(repo, prepare(r, repo)[1], test, runner)
            report["independent"] = outcome.get("execution")
            report["passed"] = report["independent"] == {
                "baseline": "failed",
                "candidate": "passed",
            }
        dest.write_text(json.dumps(report, indent=2))
        print(report, flush=True)
        if r.get("error"):
            break
    rows = [json.loads(p.read_text()) for p in folder.glob("first-*.json")]
    print(
        "Independent tests passed", sum(row["passed"] for row in rows), "of 10. Recorded", len(rows)
    )


if __name__ == "__main__":
    asyncio.run(main())
