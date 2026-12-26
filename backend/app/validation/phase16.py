"""Deterministic end-to-end evaluation. Only the Docker runner executes fixture code."""

import argparse
import asyncio
import json
import os
import subprocess
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4

from app.agents.testing_agent import prepare
from app.core.exceptions import ValidationError
from app.graph.state import Finding, Plan, Proposal, Review, TestPlan
from app.graph.workflow import run_workflow
from app.rag.retriever import Retriever
from app.repository.index import RepositoryIndex
from app.sandbox.docker import DockerRunner
from app.sandbox.execution import snapshot
from app.validation.tasks16 import TASKS


def make_repo(task, root):
    path = root / task.name
    path.mkdir()
    for file, text in task.files.items():
        (path / file).write_text(text)
    env = {
        "PATH": os.defpath,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_AUTHOR_DATE": "2025-01-01T00:00:00Z",
        "GIT_COMMITTER_DATE": "2025-01-01T00:00:00Z",
    }
    for args in (["init", "-q"], ["add", "--", *task.files], ["commit", "-qm", "agent evaluation"]):
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "core.hooksPath=/dev/null",
                *args,
            ],
            cwd=path,
            check=True,
            env=env,
        )
    return RepositoryIndex(path)


class Script:
    """Use evidence IDs returned by retrieval. No gold edits are written to disk."""

    def __init__(self, task):
        self.task = task
        self.calls = Counter()
        self.ids = {}

    async def structured(self, system, user, schema):
        data = json.loads(user)
        self.calls[schema.__name__] += 1
        task = self.task
        if schema is Plan:
            answer = {"query": task.issue, "steps": ["Locate the cited implementation files"]}
        elif schema is Finding:
            self.ids = {e["file_path"]: e["id"] for e in data["evidence"]}
            ids = [self.ids[path] for path, _, _ in task.edits if path in self.ids]
            answer = {
                "supported": len(ids) == len(task.edits),
                "diagnosis": task.issue,
                "citations": ids,
            }
        elif schema is Proposal:
            edits = [
                {"source_id": self.ids[path], "before": before, "after": after}
                for path, before, after in task.edits
            ]
            if (
                task.scenario in {"suite_failed", "candidate_failed"}
                and self.calls["Proposal"] == 1
            ):
                edits[0]["after"] = task.first
            answer = {"rationale": "Apply the fixture's proposed correction.", "edits": edits}
        elif schema is TestPlan:
            weak = task.scenario == "weak_regression" and self.calls["TestPlan"] == 1
            answer = {
                "cases": ["reported behavior"],
                "regression_test": task.first if weak else task.regression,
            }
        elif schema is Review:
            answer = {"approved": True, "feedback": "Submit for independent verification."}
        else:
            raise ValueError("Unexpected stage")
        return schema.model_validate(answer)


async def evaluate(task, repo, runner, workspace, *, guided=None):
    provider = guided if guided is not None else Script(task)
    checked = []

    async def check(result):
        _, edits = prepare(result, repo)
        checked.extend(sorted(edits))
        if set(edits) != {path for path, _, _ in task.edits}:
            result["acceptance"] = {"scope": "unexpected"}
            return
        original = snapshot(repo)
        before = await runner.run(original, task.acceptance)
        after = await runner.run({**original, **edits}, task.acceptance)
        result["acceptance"] = {"baseline": before.status, "candidate": after.status}

    result = await run_workflow(
        repo,
        task.issue,
        provider,
        runner=runner,
        recovery=True,
        iterative=guided is not None,
        search_options={} if workspace else None,
        final_check=check,
    )
    assessment = result["assessment"]
    negative = task.scenario == "acceptance_failed"
    expected = {"baseline": "failed", "candidate": "failed" if negative else "passed"}
    repairs = task.scenario in {"weak_regression", "suite_failed", "candidate_failed"}
    expected_agent = "testing" if task.scenario == "weak_regression" else "solution"
    expected_trace = ["planner", "repository", "investigator", "solution", "testing"]
    if repairs:
        if expected_agent == "solution":
            expected_trace.append("solution")
        expected_trace.append("testing")
    expected_trace.append("reviewer")
    checks = {
        "status": result["status"] == ("needs_human_review" if negative else "proposal_ready"),
        "verdict": assessment["verdict"] == ("blocked" if negative else "acceptance_passed"),
        "acceptance": result.get("acceptance") == expected,
        "execution": result.get("execution")
        == {"baseline": "failed", "candidate": "passed", "suite": "passed"},
        "scope": set(checked) == {p for p, _, _ in task.edits},
        "trace": result["trace"] == expected_trace,
        "repairs": assessment.get("repairs", 0) == int(repairs),
        "reason": assessment["decisions"] == ({task.scenario: 1} if repairs else {}),
        "test_requests": provider.calls["TestPlan"] == 1 + int(task.scenario == "weak_regression"),
        "unchanged": all((repo.repository / p).read_text() == v for p, v in task.files.items()),
    }
    return {
        "task": task.name,
        "route": "iterative" if guided is not None else ("workspace" if workspace else "direct"),
        "commit": repo.commit,
        "failed_checks": [k for k, v in checks.items() if not v],
        "status": result["status"],
        "trace": result["trace"],
        "changed_files": checked,
        "script_requests": dict(provider.calls),
        "execution": result.get("execution", {}),
        "acceptance": result.get("acceptance", {}),
        "assessment": assessment,
    }


def inspect_index(path):
    repo = RepositoryIndex(path)
    repo.prefetch(8000000)
    out = {"commit": repo.commit, "metadata_truncated": repo.truncated, "files": len(repo.files)}
    python_files = {p for p in repo.files if p.endswith((".py", ".pyi"))}
    invalid = Counter()
    for entry in repo.files.values():
        if entry.oid not in getattr(repo, "_blobs", {}):
            invalid["outside_prefetch"] += 1
            continue
        try:
            text = repo.read(entry.path)
        except ValidationError:
            invalid["binary_or_non_utf8"] += 1
        else:
            if not text.strip():
                invalid["blank"] += 1
    out["prefetch_observations"] = dict(invalid)
    for label, size, cap in (("direct", 2000000, 1500), ("expanded", 8000000, 6000)):
        start = monotonic()
        idx = Retriever(repo, mode="v15", max_bytes=size, max_chunks=cap)
        covered = {c.file_path for c in idx.chunks}
        out[label] = {
            "chunks": len(idx.chunks),
            "files_with_chunks": len(covered),
            "python_files_without_chunks": len(python_files - covered),
            "skipped": idx.skipped,
            "truncated": idx.truncated,
            "build_ms": round((monotonic() - start) * 1000, 2),
        }
        del idx
    return out


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inspect", type=Path, help="Also profile the committed local repository")
    args = parser.parse_args()
    if os.getenv("REPOPILOT_LOCAL_EMBEDDER") or os.getenv("REPOPILOT_LOCAL_RERANKER"):
        raise SystemExit("Unset local neural model paths for this evaluation.")
    os.environ["REPOPILOT_RETRIEVAL"] = "v15"
    report = {"mode": "scripted-docker", "model_calls": 0, "provider_usd": 0, "rows": []}
    if args.inspect:
        report["index"] = inspect_index(args.inspect)
        print("Index coverage", report["index"], flush=True)
    runner = DockerRunner()
    with TemporaryDirectory() as tmp:
        for task in TASKS:
            repo = make_repo(task, Path(tmp))
            for workspace in (False, True):
                print("Running", task.name, "workspace" if workspace else "direct", flush=True)
                row = await evaluate(task, repo, runner, workspace)
                report["rows"].append(row)
                print(
                    row["status"],
                    row["acceptance"],
                    "failed checks",
                    row["failed_checks"],
                    flush=True,
                )
    dest = Path("storage/validation") / f"phase16-{uuid4().hex}.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(report, indent=2))
    print("Report", dest)
    if len(report["rows"]) != 10 or any(r["failed_checks"] for r in report["rows"]):
        raise SystemExit("Phase 16 scenario failure. Inspect the JSON report.")
    print("10/10 scripted workflow checks passed, including two expected rejections.")


if __name__ == "__main__":
    asyncio.run(main())
