"""Live Gemini evaluation and optional local Studio in one process."""

import argparse
import asyncio
import getpass
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from app.core.exceptions import RepoPilotError
from app.llm.providers import gemini
from app.rag.retriever import Retriever
from app.repository.github import clone
from app.repository.index import RepositoryIndex
from app.validation.__main__ import doctor, inspect_case, run_case, save
from app.validation.cases import CASES
from app.validation.replay import REVIEWED


def confirm():
    if not sys.stdin.isatty():
        raise SystemExit("Run interactively in Terminal.")
    if os.getenv("REPOPILOT_PROVIDER") != "gemini" or os.getenv("REPOPILOT_ALLOW_PAID") != "0":
        raise SystemExit("Launch with bash start_gemini.sh")
    print(
        "Check https://aistudio.google.com/projects first. The key's project MUST show Free Tier with billing disabled. RepoPilot cannot verify billing. Google may review unpaid content. Only public, non-sensitive examples."
    )
    if (
        input(
            "Type FREE to confirm the tier and consent to these requests, or Return to cancel: "
        ).strip()
        != "FREE"
    ):
        raise SystemExit("Cancelled before model access.")
    gemini.activate(getpass.getpass("Google AI Studio API key (hidden, session only): ").strip())


def semantic(repo):
    encoder = gemini.GeminiEncoder()
    retrieval = Retriever(repo, encoder)
    hits = retrieval.search("Where is a number incremented by one?", 3)
    rank = next(
        (
            i
            for i, h in enumerate(hits, 1)
            if h.chunk.file_path == CASES["sample"].target and "def add_one" in h.chunk.content
        ),
        None,
    )
    return {
        "model": encoder.model,
        "requests": encoder.requests,
        "texts": encoder.items,
        "target_rank": rank,
        "passed": rank is not None and bool(retrieval.dense),
    }


def evaluate(which, enhanced=False):
    report = {}
    try:
        for name, case in CASES.items():
            if which not in ("all", name):
                continue
            sandbox = name == "sample"
            if sandbox and not doctor()["sandbox_image"]:
                raise SystemExit("Docker sandbox missing. Run verify_phase9.sh --github.")
            print("Cloning", case.repo, flush=True)
            with TemporaryDirectory(prefix="pilot91-") as folder:
                repo = RepositoryIndex(clone(case.repo, Path(folder)))
                inspect_case(repo, case)
                if sandbox:
                    if repo.truncated or any(
                        p not in repo.files or repo.files[p].oid != oid
                        for p, oid in REVIEWED.items()
                    ):
                        raise SystemExit("Upstream sample changed. Review before running.")
                    repo.files = {p: repo.files[p] for p in REVIEWED}
                    report["hybrid"] = semantic(repo)
                    print(report["hybrid"], flush=True)
                print("Live Gemini workflow. Allow several minutes for paced requests.", flush=True)
                row, result = asyncio.run(
                    run_case(repo, case, sandbox, int(sandbox), enhanced=enhanced)
                )
                row["issue"] = case.issue
                row["repairs"] = [
                    {"agent": r["agent"], "attempt": r["attempt"]}
                    for r in result.get("repair_history", [])
                ]
                if result.get("feedback") and "Allowed source IDs:" in result["feedback"]:
                    row["hint"] = "The proposed edit exceeded the permitted implementation scope."
                row["diff"] = result.get("diff", "")
                row["review"] = result.get("review", {})
                if sandbox:
                    row["passed"] &= row["execution"] == {
                        "baseline": "failed",
                        "candidate": "passed",
                        "suite": "passed",
                    }
                report[name] = row
                print(json.dumps(row, indent=2), flush=True)
                if not row["passed"]:
                    raise SystemExit(
                        f"{name} did not pass. Inspect the report. No provider switch."
                    )
        if not report or not all(r["passed"] for r in report.values()):
            raise SystemExit("Hybrid retrieval did not find the target in the top three.")
        print("Selected live checks passed. Requests, when included, is a static proposal only.")
    except RepoPilotError as exc:
        report["failure"] = {"code": exc.code, "passed": False}
        raise
    finally:
        if report:
            print("Report", save(f"gemini-{uuid4().hex}.json", report))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=["all", "sample", "requests", "studio"], default="all")
    parser.add_argument("--studio", action="store_true", help="Open Studio after successful checks")
    parser.add_argument(
        "--hybrid",
        action="store_true",
        help="Enable shortlist embeddings and local stage checkpoints",
    )
    args = parser.parse_args()
    if args.hybrid:
        print(
            "Hybrid mode sends public snippets and issues for embeddings, and caches code and stage results locally."
        )
    try:
        confirm()
        if args.only != "studio":
            evaluate(args.only, args.hybrid)
        if args.studio or args.only == "studio":
            from app.studio.__main__ import main as studio

            sys.argv = ["studio"]
            studio()
    except RepoPilotError as exc:
        parser.exit(1, exc.public_message + "\n")
    except (KeyboardInterrupt, EOFError):
        parser.exit(130, "Session closed.\n")


if __name__ == "__main__":
    main()
