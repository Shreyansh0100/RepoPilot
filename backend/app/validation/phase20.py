"""A reproducible scripted workflow and an optional pinned public investigation."""

import argparse
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.graph.workflow import run_workflow
from app.investigation.actions import Action
from app.investigation.loop import investigate
from app.repository.index import RepositoryIndex
from app.studio.demo import ISSUE, Example, fixture


class Script(Example):
    def __init__(self):
        super().__init__()
        self.actions = iter(
            [
                Action(
                    tool="exact", argument="is_expired(", check="Look for a separate expiry helper"
                ),
                Action(
                    tool="read",
                    argument="sessions.py",
                    check="Check the alternative expiry boundary",
                ),
                Action(
                    tool="finish",
                    argument="Equality passes expiry validation.",
                    check="Boundary confirmed",
                    citations=[1],
                    quotes=["return now <= expires_at"],
                ),
            ]
        )

    async def structured(self, system, user, schema):
        if schema is Action:
            return next(self.actions)
        return await super().structured(system, user, schema)


async def demo(docker=False):
    from app.sandbox.docker import DockerRunner

    with TemporaryDirectory() as d:
        repo = RepositoryIndex(fixture(Path(d)))
        result = await run_workflow(
            repo, ISSUE, Script(), iterative=True, runner=DockerRunner() if docker else None
        )
        if result["status"] != "proposal_ready" or result["verification"] != (
            "regression_passed" if docker else "unexecuted"
        ):
            raise RuntimeError(
                str(result.get("feedback") or result.get("hint") or result["status"])
            )
        return result


async def public(path, local):
    from app.core.config import get_settings
    from app.llm.providers.gemini import GeminiProvider
    from app.validation.gemini import confirm

    repo = RepositoryIndex(path)
    if repo.commit != "a2041abbd9a840b67d3e0567852ac548303bbdde":
        raise SystemExit("Unexpected FastAPI commit")
    issue = "Where are dependencies resolved before executing an endpoint?"
    if local:
        from app.investigation.tools import Toolkit

        kit = Toolkit(repo, issue)
        for kind, arg in [
            ("search", issue),
            ("callers", "solve_dependencies"),
            ("callees", "solve_dependencies"),
        ]:
            hits, route, _ = kit.execute(Action(tool=kind, argument=arg, check="Transport check"))
            print(kind, route, len(hits), "source intervals")
            if kind == "search" and (route not in {"mcp", "intent+mcp"} or not hits):
                raise SystemExit("Expected verified local MCP search")
        return
    confirm()
    model = GeminiProvider(get_settings())
    model.meter.stop_after_tokens = 24000
    result = await investigate(repo, {"issue": issue, "plan": {"query": issue}}, model, 10000)
    print(json.dumps({"question": issue, "usage": model.meter.report(), **result}, indent=2))
    if "finding" not in result:
        raise SystemExit("No supported finding")
    cited = set(result["finding"]["citations"])
    if not any(
        e["id"] in cited
        and e["file_path"] == "fastapi/dependencies/utils.py"
        and "def solve_dependencies(" in result["investigation"]["quotes"][e["id"]]
        for e in result["evidence"]
    ):
        raise SystemExit("The expected definition was not cited. Review the reported evidence.")
    print("Expected definition cited. Review the diagnosis separately.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--docker", action="store_true")
    group.add_argument("--gemini", type=Path)
    group.add_argument("--local", type=Path)
    args = parser.parse_args()
    if args.gemini or args.local:
        asyncio.run(public(args.gemini or args.local, bool(args.local)))
    else:
        run = asyncio.run(demo(args.docker))
        print(
            json.dumps(
                {k: run[k] for k in ("status", "verification", "investigation", "diff")}, indent=2
            )
        )
