"""Paired relationship evidence diagnostics and Phase 12 preservation checks."""

import argparse
import hashlib
import json
import statistics
from importlib.metadata import distribution
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace
from uuid import uuid4

from app.rag.retriever import Retriever
from app.rag.workspace import rank
from app.repository.index import RepositoryIndex
from app.validation.compare12 import PROJECTS, acquire, cases

# One or more positive excerpts per query. No labels are sent to the retriever.
PROBES = {
    "repopilot": [
        (
            "Who calls github_url?",
            [
                ("app/repository/github.py", "url = github_url(value)"),
                ("app/studio/server.py", "github_url(job.url)"),
            ],
        ),
        (
            "What does app.repository.github.clone call?",
            [
                ("app/repository/github.py", "def github_url("),
                ("app/repository/github.py", "def git("),
            ],
        ),
        (
            "Which tests cover github_url?",
            [
                ("tests/test_repository.py", "github_url(url)"),
                ("tests/test_repository.py", "assert github_url("),
            ],
        ),
        (
            "What does app.agents.testing_agent.preview call?",
            [("app/agents/testing_agent.py", "def prepare(")],
        ),
        (
            "Who calls app.graph.workflow.run_workflow?",
            [
                ("app/studio/server.py", "await run_workflow("),
                ("app/validation/replay.py", "await run_workflow("),
            ],
        ),
        (
            "Subclasses of RepoPilotError",
            [
                ("app/llm/meter.py", "class LiveError("),
                ("app/repository/github.py", "class RepositoryError("),
            ],
        ),
        (
            "What does LiveError inherit from?",
            [("app/core/exceptions.py", "class RepoPilotError(")],
        ),
        (
            "Who imports app.rag.embeddings?",
            [("app/rag/workspace.py", "from app.rag.embeddings import encode")],
        ),
        (
            "Callers of SparseIndex.vector",
            [
                ("app/rag/embeddings.py", "q = self.vector("),
                ("app/rag/embeddings.py", "self.rows = [self.vector("),
            ],
        ),
        (
            "What is the impact of app.agents.testing_agent.prepare?",
            [
                ("app/agents/testing_agent.py", "return prepare("),
                ("app/agents/testing_agent.py", "diff, patched = prepare("),
            ],
        ),
    ],
    "dotenv": [
        ("Who calls parse_stream?", [("main.py", "with_warn_for_invalid_lines(parse_stream(")]),
        ("Where is parse_variables called?", [("main.py", "atoms = parse_variables(")]),
        (
            "Subclasses of Atom",
            [("variables.py", "class Literal(Atom)"), ("variables.py", "class Variable(Atom)")],
        ),
        ("What does parse_stream call?", [("parser.py", "def parse_binding(")]),
    ],
    "httpx": [
        ("Who calls encode_json?", [("_content.py", "return encode_json(json)")]),
        ("Who invokes encode_request?", [("_models.py", "headers, stream = encode_request(")]),
        ("Callers of encode_response", [("_models.py", "headers, stream = encode_response(")]),
        (
            "What does encode_request call?",
            [("_content.py", "def encode_multipart_data("), ("_content.py", "def encode_json(")],
        ),
    ],
    "starlette": [
        (
            "Subclasses of BaseRoute",
            [
                ("routing.py", "class Route(BaseRoute)"),
                ("routing.py", "class Mount(BaseRoute)"),
                ("routing.py", "class Host(BaseRoute)"),
                ("routing.py", "class WebSocketRoute(BaseRoute)"),
            ],
        ),
        ("Who calls compile_path?", [("routing.py", "= compile_path(")]),
        ("What does WebSocketRoute inherit from?", [("routing.py", "class BaseRoute:")]),
        ("Who calls replace_params?", [("routing.py", "= replace_params(")]),
    ],
}


class Corpus:
    truncated = False

    def __init__(self, name):
        if name == "repopilot":
            repo = RepositoryIndex(Path(".."))
            repo.files = {
                p: e
                for p, e in repo.files.items()
                if p.startswith(("backend/app/", "backend/tests/")) and p.endswith(".py")
            }
            repo.prefetch(8000000)
            self.text = {p: repo.read(p) for p in sorted(repo.files)}
            self.commit = repo.commit
            self.prefix = "backend/"
        else:
            dist = distribution("python-dotenv" if name == "dotenv" else name)
            folder = Path(dist.locate_file(name))
            self.text = {
                name + "/" + p.relative_to(folder).as_posix(): p.read_text(encoding="utf8")
                for p in sorted(folder.rglob("*.py"))
                if p.is_file()
            }
            self.commit = dist.version
            self.prefix = name + "/"
        self.files = {
            p: SimpleNamespace(path=p, size=len(t.encode())) for p, t in self.text.items()
        }
        self.digest = hashlib.sha256(json.dumps(self.text, sort_keys=True).encode()).hexdigest()

    def read(self, path):
        return self.text[path]


def evidence(index, q, direct):
    if direct:
        return [
            (h.chunk.file_path, h.chunk.start_line, h.chunk.end_line) for h in index.search(q, 10)
        ]
    return [
        (c["file_path"], c["start_line"], c["end_line"])
        for c in rank(index, q, q, 16000)["evidence"]
    ]


def measure(repo, questions, direct):
    result = {}
    for mode in ("v12", "v14"):
        start = perf_counter()
        idx = Retriever(repo, mode=mode, max_bytes=8_000_000, max_chunks=6000)
        build = round((perf_counter() - start) * 1000, 2)
        rows = []
        for q, labels in questions:
            truth = {
                (repo.prefix + p, n)
                for p, needle in labels
                for n, line in enumerate(repo.read(repo.prefix + p).splitlines(), 1)
                if needle in line
            }
            if not all(
                any(needle in line for line in repo.read(repo.prefix + p).splitlines())
                for p, needle in labels
            ):
                raise SystemExit("Source changed. Review labels for " + q)
            start = perf_counter()
            hits = evidence(idx, q, direct)
            ms = round((perf_counter() - start) * 1000, 2)
            positions = [
                next((i for i, (f, a, b) in enumerate(hits, 1) if p == f and a <= n <= b), None)
                for p, n in sorted(truth)
            ]
            rows.append(
                {
                    "q": q,
                    "ms": ms,
                    "labels": sorted(truth),
                    "positions": positions,
                    "hits": hits,
                    "route": idx.relations.last["status"] if idx.relations else "baseline",
                }
            )
        result[mode] = {
            "build_ms": build,
            "first_ms": rows[0]["ms"],
            "median_ms": statistics.median(r["ms"] for r in rows),
            "hit1": sum(1 in r["positions"] for r in rows),
            "hit5": sum(any(i and i <= 5 for i in r["positions"]) for r in rows),
            "lines10": sum(sum(i is not None for i in r["positions"]) for r in rows),
            "targets": sum(len(r["labels"]) for r in rows),
            "rows": rows,
        }
        del idx
    return result


def preserve(root, failed, modes=("v12", "v14")):
    old, new = modes
    rows = []
    for project in sorted(PROJECTS):
        folder = root / ("click-8.2.1" if project == "click" else project)
        path = folder / "repository.git"
        if not path.exists():
            # Never mutate the Phase 12 worktree, even on a cache miss.
            local = Path("storage/validation/phase14-snapshots") / folder.name
            local.mkdir(parents=True, exist_ok=True)
            path = local / "repository.git"
            if not path.exists():
                print("Fetching public snapshot", project, flush=True)
                path = acquire(project, local.resolve())
        repo = RepositoryIndex(path)
        repo.prefetch(8_000_000)
        print("Checking", project, repo.commit, flush=True)
        for direct in (True, False):
            subset = [
                row for row in cases() if row[0] == project and (row[1] == "benchmark24") == direct
            ]
            if not subset:
                continue
            group = []
            for _, name, file, symbol, q in subset:
                lines = [s.line for s in repo.symbols(file) if s.name == symbol]
                if len(lines) != 1:
                    raise SystemExit(f"Snapshot mismatch for {project} {file} {symbol}")
                group.append(
                    {
                        "query": q,
                        "group": name,
                        "project": project,
                        "commit": repo.commit,
                        "file": file,
                        "line": lines[0],
                    }
                )
            for mode in modes:
                idx = Retriever(
                    repo,
                    mode=mode,
                    max_bytes=2_000_000 if direct else 8_000_000,
                    max_chunks=1500 if direct else 6000,
                )
                for row in group:
                    row[mode] = evidence(idx, row["query"], direct)
                del idx
            rows.extend(group)
    if len(rows) != 110 or any(r[old] != r[new] for r in rows):
        failed.append("Prior evidence mismatch or missing questions")
    print("Identical ranked evidence", sum(r[old] == r[new] for r in rows), "/", len(rows))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-root", type=Path)
    args = parser.parse_args()
    failed = []
    report = {"failed": failed}
    for name, questions in PROBES.items():
        repo = Corpus(name)
        report[name] = {"revision": repo.commit, "digest": repo.digest}
        for direct in (True, False):
            route = "search" if direct else "workspace"
            result = measure(repo, questions, direct)
            report[name][route] = result
            for mode, v in result.items():
                print(name, route, mode, {k: n for k, n in v.items() if k != "rows"}, flush=True)
            if any(r["route"] not in {"matched", "limited"} for r in result["v14"]["rows"]):
                failed.append([name, route, "unresolved relationship"])
    for route in ("search", "workspace"):
        for field in ("hit1", "hit5", "lines10"):
            delta = sum(
                report[n][route]["v14"][field] - report[n][route]["v12"][field] for n in PROBES
            )
            if delta < 0 or (field == "hit1" and delta == 0):
                failed.append([route, field])
    if args.snapshot_root:
        report["compatibility"] = preserve(args.snapshot_root, failed)
    path = Path("storage/validation") / f"phase14-{uuid4().hex}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2))
    print("Report", path, "Gate failures", failed)
    if failed:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
