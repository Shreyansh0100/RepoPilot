"""Propose and review a change with optional Docker test execution."""

import argparse
import asyncio
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from app.core.config import get_settings
from app.core.exceptions import RepoPilotError
from app.graph.demo import ISSUE, DemoProvider, fixture
from app.graph.workflow import run_workflow
from app.llm.base import ModelProvider
from app.llm.factory import create_provider
from app.memory.config import MemoryConfig
from app.memory.store import Store, scope_for
from app.repository.github import clone
from app.repository.index import RepositoryIndex
from app.sandbox.docker import DockerRunner


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--demo", action="store_true")
    group.add_argument("--local", type=Path)
    group.add_argument("--github")
    parser.add_argument(
        "--live",
        action="store_true",
        help="Send issue and selected source excerpts to the configured paid model",
    )
    parser.add_argument(
        "--recovery", action="store_true", help="Use bounded test-specific repairs and emit assessment"
    )
    parser.add_argument("--max-repairs", type=int, choices=range(4), default=2)
    parser.add_argument("issue", nargs="?")
    parser.add_argument(
        "--sandbox",
        action="store_true",
        help="Run Python tests in Docker. With --live failure excerpts may go to the model.",
    )
    parser.add_argument(
        "--persist",
        action="store_true",
        help="Store run metadata and recall tested paths for this repository.",
    )
    args = parser.parse_args()
    if args.demo and (args.issue or args.live):
        parser.error("Demo uses a fixed issue and scripted responses.")
    if not args.demo and (
        not args.live or not args.issue or not args.issue.strip() or len(args.issue) > 500
    ):
        parser.error("Real repositories require --live and a 1–500 character issue.")
    try:
        with TemporaryDirectory(prefix="repopilot-") as tmp:
            root = Path(tmp)
            provider: ModelProvider
            if args.demo:
                repo, issue, provider, budget = fixture(root), ISSUE, DemoProvider(), 8000
            else:
                settings = get_settings()
                provider = create_provider(settings)
                budget = settings.llm_context_budget
                issue = args.issue
                repo = clone(args.github, root) if args.github else args.local
            result = asyncio.run(
                run_workflow(
                    RepositoryIndex(repo),
                    issue,
                    provider,
                    args.max_repairs,
                    budget,
                    DockerRunner() if args.sandbox else None,
                    recovery=args.recovery,
                    store=Store(MemoryConfig()) if args.persist else None,
                    scope=scope_for(
                        args.github.rstrip("/").removesuffix(".git").lower()
                        if args.github
                        else str(repo.resolve()),
                        args.demo,
                    ),
                )
            )
            print(json.dumps({"mode": "scripted" if args.demo else "live", **result}, indent=2))
            if result["status"] != "proposal_ready":
                raise SystemExit(2)
    except RepoPilotError as exc:
        parser.exit(1, f"{exc.code}: {exc.public_message}\n")
    except (OSError, subprocess.SubprocessError):
        parser.exit(1, "Could not prepare Git repository.\n")


if __name__ == "__main__":
    main()
