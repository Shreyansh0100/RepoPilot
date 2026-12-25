"""Read-only GitHub validation. Paid calls always require --live."""

import argparse
import asyncio
import getpass
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4

from app.agents.testing_agent import prepare
from app.core.config import get_settings
from app.core.exceptions import RepoPilotError
from app.graph.state import Plan, WorkflowState
from app.graph.workflow import run_workflow
from app.llm.factory import create_provider, selected
from app.llm.meter import LiveError, elapsed
from app.llm.policy import enabled
from app.repository.github import clone
from app.repository.index import RepositoryIndex
from app.sandbox.docker import IMAGE, DockerRunner
from app.sandbox.execution import snapshot
from app.validation.cases import ACCEPTANCE, CASES, Case

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "storage" / "validation"


def configure():
    path = ROOT / ".env.openai"
    if os.getenv("OPENAI_API_KEY") is not None:
        raise SystemExit("An environment key takes priority. Use it or unset OPENAI_API_KEY first.")
    if path.exists() or path.is_symlink():
        raise SystemExit(
            "Keeping existing backend/.env.openai. Edit it privately to replace the key."
        )
    if not sys.stdin.isatty():
        raise SystemExit("Use an interactive terminal.")
    key = getpass.getpass("Paste your OpenAI API key (hidden), then press Return: ").strip()
    if not re.fullmatch(r"sk-[A-Za-z0-9_-]{12,}", key):
        raise SystemExit("Unexpected key format. Nothing saved.")
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as out:
        out.write(f"OPENAI_API_KEY={key}\nLLM_MODEL=gpt-5.4-mini\nLLM_CALL_LIMIT=10\n")
    print("Created backend/.env.openai. Restart Studio for it to take effect.")


def doctor():
    settings = get_settings()
    docker = False
    try:
        docker = (
            subprocess.run(
                ["docker", "image", "inspect", IMAGE], capture_output=True, timeout=8, check=False
            ).returncode
            == 0
        )
    except (OSError, subprocess.TimeoutExpired):
        pass
    return {
        "paid_enabled": enabled(settings),
        "configured": bool(
            settings.openai_api_key and settings.openai_api_key.get_secret_value().strip()
        ),
        "model": settings.llm_model,
        "request_limit": settings.llm_call_limit,
        "sandbox_image": docker,
    }


def inspect_case(repo: RepositoryIndex, case: Case):
    if case.target not in repo.files or not any(
        s.name == case.symbol for s in repo.symbols(case.target)
    ):
        raise SystemExit("Expected symbol missing. Review upstream changes before running.")
    return {
        "url": case.repo,
        "commit": repo.commit,
        "indexed_files": len(repo.files),
        "truncated": repo.truncated,
        "target": case.target,
        "symbol": case.symbol,
        "issue": case.issue,
    }


async def acceptance(repo: RepositoryIndex, result: WorkflowState, runner: DockerRunner) -> dict:
    _, changes = prepare(result, repo)
    if set(changes) != {CASES["sample"].target}:
        return {"scope": "unexpected_files"}
    files = snapshot(repo)
    before = await runner.run(files, ACCEPTANCE)
    after = await runner.run({**files, **changes}, ACCEPTANCE)
    return {"baseline": before.status, "candidate": after.status}


async def run_case(
    repo: RepositoryIndex, case: Case, sandbox: bool, repairs: int, *, enhanced=False
):
    settings = get_settings()
    runner = DockerRunner() if sandbox else None
    if runner:
        if not doctor()["sandbox_image"]:
            raise SystemExit(
                "Start Docker Desktop and build repopilot-sandbox:6 before model calls."
            )
        snapshot(repo)
    start = monotonic()
    provider = create_provider(settings)
    options = None
    if enhanced and selected() == "gemini":
        from app.llm.providers.gemini import GeminiEncoder
        from app.llm.resume import Resume

        folder = ROOT / "storage" / "phase10"
        provider = Resume(provider, folder, case.repo, repo.commit, case.issue, sandbox)
        options = {"encoder": GeminiEncoder(), "cache": folder}
    result = await run_workflow(
        repo,
        case.issue,
        provider,
        repairs,
        settings.llm_context_budget,
        runner,
        search_options=options,
    )
    check = {}
    if result["status"] == "proposal_ready" and result.get("diff"):
        _, files = prepare(result, repo)
        check = {"scope": "target_only" if set(files) == {case.target} else "unexpected_files"}
        if runner:
            check = await acceptance(repo, result, runner)
    passed = result["status"] == "proposal_ready" and (
        check == {"baseline": "failed", "candidate": "passed"}
        if sandbox
        else check == {"scope": "target_only"}
    )
    return {
        "commit": repo.commit,
        "url": case.repo,
        "duration_ms": elapsed(start),
        "status": result["status"],
        "error": result.get("error"),
        "hint": result.get("hint"),
        "trace": result["trace"],
        "attempts": result["attempts"],
        "retrieval": result.get("retrieval", {}),
        "partial_index": result.get("partial_index", False),
        "resumed_stages": result.get("resumed_stages", []),
        "usage": provider.meter.report(),
        "provider": selected(),
        "execution": result.get("execution", {}),
        "acceptance": check,
        "mode": "docker" if sandbox else "static_preview",
        "passed": passed,
    }, result


def save(name: str, data: dict):
    DATA.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = DATA / name
    with os.fdopen(
        os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW, 0o600), "w"
    ) as out:
        json.dump(data, out, indent=2)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    for cmd in ("configure", "doctor", "probe", "inspect", "run"):
        sub = subs.add_parser(cmd)
        if cmd in {"probe", "run"}:
            sub.add_argument(
                "--live",
                required=True,
                action="store_true",
                help="Authorize the selected live provider",
            )
        if cmd in {"inspect", "run"}:
            sub.add_argument("case", choices=CASES)
        if cmd == "run":
            sub.add_argument("--sandbox", action="store_true")
            sub.add_argument("--repairs", choices=range(4), type=int, default=1)
    args = parser.parse_args()
    try:
        if args.action == "configure":
            configure()
            return
        if args.action == "doctor":
            print(json.dumps(doctor(), indent=2))
            return
        if args.action == "probe":
            settings = get_settings().model_copy(update={"llm_call_limit": 1})
            provider = create_provider(settings)
            try:
                plan = asyncio.run(
                    provider.structured(
                        "Return a one-step plan with query 'add_one'.",
                        "Locate add_one in a sample Python module.",
                        Plan,
                    )
                )
            except LiveError as exc:
                if exc.code == "CALL_LIMIT":
                    raise SystemExit(
                        "Transient failure on the single probe. Check connectivity and rate limits."
                    ) from exc
                raise
            print(
                json.dumps(
                    {"structured_output": bool(plan.steps), "usage": provider.meter.report()},
                    indent=2,
                )
            )
            return
        case = CASES[args.case]
        stamp = args.case + ".json"
        if args.action == "run":
            if args.sandbox and args.case != "sample":
                parser.error(
                    "Requests is preview-only. Its dependencies are outside the sandbox image."
                )
            if not (DATA / stamp).is_file():
                parser.error("Run inspect for this case first.")
        with TemporaryDirectory(prefix="repopilot-check-") as tmp:
            repo = RepositoryIndex(clone(case.repo, Path(tmp)))
            details = inspect_case(repo, case)
            if args.action == "inspect":
                save(stamp, details)
                print(json.dumps(details, indent=2))
                return
            if details != json.loads((DATA / stamp).read_text()):
                parser.error("Snapshot changed. Repeat inspect and review the new commit.")
            report, result = asyncio.run(run_case(repo, case, args.sandbox, args.repairs))
            report["report_file"] = str(DATA / (uuid4().hex + ".json"))
            save(Path(report["report_file"]).name, report)
            print(json.dumps(report, indent=2))
            print(
                json.dumps(
                    {
                        "preview": result.get("diff", ""),
                        "feedback": result.get("feedback", "")[:500],
                    },
                    indent=2,
                )
            )
            if not report["passed"]:
                raise SystemExit(2)
    except RepoPilotError as exc:
        parser.exit(1, f"{exc.code}: {exc.public_message}\n")


if __name__ == "__main__":
    main()
