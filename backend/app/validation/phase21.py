"""Frozen definition localization, paired on identical Python sources."""

import argparse
import ast
import asyncio
import hashlib
import json
import math
import statistics
import time
from importlib.metadata import distribution
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from app.investigation.actions import Action
from app.investigation.tools import Toolkit

HERE = Path(__file__).parent
NAMES = ("coverage", "tiktoken", "charset_normalizer", "langchain_core")
OUT = Path("storage/validation")


def fingerprint(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def snapshot(name):
    dist = distribution(name)
    root = Path(dist.locate_file(name))
    sources = {
        p.relative_to(root.parent).as_posix(): p.read_bytes().decode("utf8").replace("\r\n", "\n")
        for p in sorted(root.rglob("*.py"))
        if p.is_file() and not p.is_symlink()
    }
    if not sources:
        raise ValueError(name)
    record = {"version": dist.version, "files": len(sources), "digest": fingerprint(sources)}
    repo = SimpleNamespace(
        files={p: SimpleNamespace(size=len(s.encode()), path=p) for p, s in sources.items()},
        commit="wheel:" + record["digest"],
        truncated=False,
        read=sources.__getitem__,
        prefetch=lambda _: None,
    )
    return repo, record


def suite():
    specs = [line.split("|") for line in (HERE / "queries21.txt").read_text().splitlines()]
    if len(specs) != 32 or len({q for _, _, q in specs}) != 32:
        raise ValueError("Question drift")
    repos = {}
    records = {}
    rows = []
    for name in NAMES:
        repo, records[name] = snapshot(name)
        repos[name] = repo
        for p, label, q in specs:
            if not p.startswith(name + "/"):
                continue
            matches = [
                n.lineno
                for n in ast.walk(ast.parse(repo.read(p)))
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == label
            ]
            if len(matches) != 1:
                raise ValueError((p, label, matches))
            rows.append((name, p, matches[0], q))
    if any(sum(r[0] == n for r in rows) != 8 for n in NAMES):
        raise ValueError("Incomplete suite")
    lock = {
        "packages": records,
        "questions": fingerprint(rows),
        "primary": "hits@5",
        "minimum_delta": 1,
        "max_top1_loss": 0,
    }
    return repos, rows, lock


def rank(chunks, path, line):
    return next(
        (
            i
            for i, c in enumerate(chunks[:8], 1)
            if c.file_path == path and c.start_line <= line <= c.end_line
        ),
        None,
    )


def stats(rows, key):
    ranks = [r[key] or 99 for r in rows]
    return {
        "n": len(rows),
        **{f"hits@{k}": sum(i <= k for i in ranks) for k in (1, 3, 5, 8)},
        "mrr@8": round(statistics.mean(1 / i if i <= 8 else 0 for i in ranks), 4),
    }


def summarize(rows):
    a, b = (stats(rows, v) for v in ("v20", "v21"))
    wins = sum((r["v20"] or 99) > 5 >= (r["v21"] or 99) for r in rows)
    losses = sum((r["v21"] or 99) > 5 >= (r["v20"] or 99) for r in rows)
    n = wins + losses
    p = min(1, 2 * sum(math.comb(n, i) for i in range(min(wins, losses) + 1)) / 2**n)
    return {"v20": a, "v21": b, "wins@5": wins, "losses@5": losses, "paired_sign_p": round(p, 5)}


def paired(repos, rows):
    out = []
    for num, (name, path, line, q) in enumerate(rows):
        print(f"{num + 1}/{len(rows)} {name}", flush=True)
        row = {"package": name, "target": f"{path}:{line}", "question": q}
        action = Action(tool="search", argument=q, check="Locate behavior")
        for version in ("v20", "v21") if num % 2 == 0 else ("v21", "v20"):
            start = time.perf_counter()
            kit = Toolkit(repos[name], q, optimized=version == "v21", external=False)
            chunks, route, _ = kit.execute(action)
            row[version + "_ms"] = round(1000 * (time.perf_counter() - start), 2)
            row[version] = rank(chunks, path, line)
            row[version + "_route"] = route
            row[version + "_partial"] = kit.partial
        out.append(row)
    summary = summarize(out)
    groups = {n: summarize([r for r in out if r["package"] == n]) for n in repos}
    timing = {v: round(statistics.median(r[v + "_ms"] for r in out), 2) for v in ("v20", "v21")}
    return {"overall": summary, "packages": groups, "cold_median_ms": timing, "rows": out}


def gate(report, lock):
    s = report["overall"]
    return (
        s["v21"]["hits@5"] - s["v20"]["hits@5"] >= lock["minimum_delta"]
        and s["v21"]["hits@1"] >= s["v20"]["hits@1"] - lock["max_top1_loss"]
        and s["v21"]["n"] == s["v20"]["n"] == 32
    )


def git_suite(manifest):
    """Allow fresh questions on a local, pre-pinned checkout. Never import repository code."""
    from app.repository.index import RepositoryIndex

    data = json.loads(manifest.read_text())
    repo = RepositoryIndex(Path(data["checkout"]).expanduser())
    if repo.commit != data["commit"]:
        raise ValueError("Expected the exact pinned commit")
    rows = []
    seen = set()
    for question, path, symbol in data["questions"]:
        if not question.strip() or question in seen:
            raise ValueError("Empty or duplicate question")
        seen.add(question)
        if path not in repo.files or not path.endswith(".py"):
            raise ValueError("Expected an indexed Python path")
        lines = [
            n.lineno
            for n in ast.walk(ast.parse(repo.read(path)))
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == symbol
        ]
        if len(lines) != 1:
            raise ValueError("Expected a unique target")
        rows.append(("git", path, lines[0], question))
    if not rows:
        raise ValueError("Empty manifest")
    return {"git": repo}, rows, {"commit": repo.commit, "questions": fingerprint(rows)}


async def live(repos, rows, index):
    from app.core.config import get_settings
    from app.investigation.loop import investigate
    from app.llm.providers.gemini import GeminiProvider
    from app.validation.gemini import confirm

    name, path, line, q = rows[index - 1]
    print(
        "One public package investigation. Up to six requests. Source excerpts sent to Google.",
        name,
        q,
    )
    confirm()
    provider = GeminiProvider(get_settings())
    provider.meter.stop_after_tokens = 24000
    start = time.perf_counter()
    r = await investigate(repos[name], {"issue": q, "plan": {"query": q}}, provider, 8000)
    cited = set(r.get("finding", {}).get("citations", []))
    located = [
        e["id"]
        for e in r["evidence"]
        if e["file_path"] == path and e["start_line"] <= line <= e["end_line"]
    ]
    return {
        "case": index,
        "question": q,
        "target": f"{path}:{line}",
        "stop": r["investigation"]["stop"],
        "citation_failures": r["investigation"]["citation_failures"],
        "final_reason": r["investigation"]["final_reason"],
        "spans": r["investigation"].get("spans", []),
        "model": provider.meter.report(),
        "duration_ms": round((time.perf_counter() - start) * 1000),
        "target_retrieved": bool(located),
        "target_cited": any(
            span["id"] in cited.intersection(located) and span["start"] <= line <= span["end"]
            for span in r["investigation"].get("spans", [])
        ),
        "diagnosis": r.get("finding", {}).get("diagnosis"),
        "error": r.get("error"),
        "evidence": [{k: v for k, v in e.items() if k != "content"} for e in r["evidence"]],
        "cited": sorted(cited),
        "quotes": r["investigation"].get("quotes", {}),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    g = parser.add_mutually_exclusive_group()
    g.add_argument("--live", choices=range(1, 33), type=int)
    g.add_argument("--git", type=Path)
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    if args.git:
        repos, rows, lock = git_suite(args.git)
    else:
        repos, rows, lock = suite()
        if lock != json.loads((HERE / "freeze21.json").read_text()):
            raise SystemExit(
                "Source or question drift. Check uv sync --locked. Do not regenerate the freeze file."
            )
    if args.live:
        result = asyncio.run(live(repos, rows, args.live))
        ok = result["target_cited"]
    else:
        result = paired(repos, rows)
        ok = bool(args.git) or gate(result, lock)
    dest = OUT / f"phase21-{uuid4().hex}.json"
    dest.write_text(json.dumps({"manifest": lock, **result}, indent=2))
    print(json.dumps({k: v for k, v in result.items() if k != "rows"}, indent=2))
    print("Report", dest)
    if not ok:
        raise SystemExit("Expected citation or frozen comparison threshold not met.")
    if args.git:
        print("Exploratory run. No acceptance threshold applied.")


if __name__ == "__main__":
    main()
