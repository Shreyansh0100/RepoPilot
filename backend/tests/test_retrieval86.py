"""Offline regressions for source ranking and evaluation."""

import json
import subprocess

import pytest

from app.agents.repository_agent import retrieve
from app.rag import benchmark
from app.rag.ranking import definitions, parts
from app.rag.retriever import Retriever
from app.repository.index import RepositoryIndex

TARGET = "src/requests/utils.py"
NAME = "get_encoding_from_headers"


def snapshot(path, files):
    for file, body in files.items():
        target = path / file
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body)
    for args in [
        ["init", "-q"],
        ["add", "."],
        [
            "-c",
            "user.name=RepoPilot",
            "-c",
            "user.email=test@example.org",
            "commit",
            "-qm",
            "fixture",
        ],
    ]:
        subprocess.run(["git", *args], cwd=path, check=True)
    return RepositoryIndex(path)


@pytest.fixture(scope="module")
def repo(tmp_path_factory):
    return snapshot(
        tmp_path_factory.mktemp("source"),
        {
            TARGET: "@decorate\nasync def get_encoding_from_headers(headers):\n    return headers.get('charset')\n"
            + "    # unrelated context\n" * 28,
            "src/requests/adapters.py": "from .utils import get_encoding_from_headers\n",
            "tests/test_headers.py": "def get_encoding_from_headers(): pass\n",
            "README.md": "get_encoding_from_headers\n",
            "other.py": "class Other:\n    def run(self): pass\n",
            "src/app.py": "class Server:\n    @wrap\n    def run(self): return 42\n",
            "broken.py": "def invalid(\n",
            "src/client.ts": "export const parseHTTPHeader = 1",
            "src/sample/simple.py": "def add_one(number): return number + 1\n",
        },
    )


@pytest.mark.parametrize(
    "query",
    [
        NAME,
        NAME.upper(),
        "getEncodingFromHeaders",
        "get encoding from headers",
        "Where is get_encoding_from_headers() defined?",
    ],
)
def test_request_regression(repo, query):
    engine = Retriever(repo)
    first = engine.search(query, 3)[0]
    assert first.chunk.file_path == TARGET
    assert first.symbol == NAME and first.chunk.start_line == 1
    assert first.score == pytest.approx(sum(first.signals.values()))
    assert first == engine.search(query, 1)[0]


def test_baseline_misses(repo):
    assert Retriever(repo, baseline=True).search(NAME, 1)[0].chunk.file_path != TARGET


def test_owner_and_path(repo):
    r = Retriever(repo)
    assert r.search("Server.run")[0].chunk.file_path == "src/app.py"
    assert r.search("Other.run")[0].chunk.file_path == "other.py"
    assert r.search("run in `src/app.py`")[0].chunk.file_path == "src/app.py"
    assert r.search(NAME + " tests/test_headers.py")[0].chunk.file_path == "tests/test_headers.py"


def test_fallback(repo):
    r = Retriever(repo)
    assert not r.search("missingXYZ123")
    assert r.search("parseHTTPHeader")[0].chunk.file_path == "src/client.ts"
    assert r.search("invalid")[0].symbol is None
    assert parts("parseHTTPHeader") == ("parse", "http", "header")


def test_ast_rejects_fake_definitions():
    assert not definitions("x.py", 'x = "def spoof(): pass"\n# def fake(): pass')
    assert not definitions("x.py", "def missing(")
    assert not definitions("x.txt", "def spoof(): pass")


def test_agent_gets_definition(repo):
    state = {"issue": f"In {TARGET}, extend {NAME} to handle JSON.", "plan": {"query": "headers"}}
    data = retrieve(state, Retriever(repo), 1500)["evidence"]
    assert data[0]["file_path"] == TARGET and data[0]["id"] == 1
    assert len({(e["file_path"], e["start_line"]) for e in data}) == len(data)
    assert not retrieve(state, Retriever(repo), 1)["evidence"]


def test_source_budget(tmp_path):
    repo = snapshot(tmp_path, {"README.md": "x" * 300, "src/main.py": "def small(): pass"})
    r = Retriever(repo, max_bytes=100)
    assert r.truncated and r.search("small")[0].symbol == "small"


def test_file_cap(tmp_path):
    repo = snapshot(
        tmp_path,
        {
            "lib.py": "#" + ("a" * 265000) + "\ndef foo(): pass",
            "large.py": "#" * 512001,
            "large.md": "a" * 256001,
        },
    )
    assert set(repo.files) == {"lib.py"} and repo.truncated
    assert not RepositoryIndex(tmp_path, legacy_limits=True).files
    assert Retriever(repo).search("foo")[0].symbol == "foo"


def test_metrics_include_misses():
    rows = [{"new": {"rank": r, "ms": [i]}} for i, r in enumerate([1, 2, 5, None], 1)]
    assert benchmark.metrics(rows, "new") == {
        "queries": 4,
        "recall@1": 0.25,
        "recall@3": 0.5,
        "recall@5": 0.75,
        "mrr@20": 0.425,
        "median_ms": 2.5,
        "p95_ms": 4,
    }


def test_benchmark_local(repo, monkeypatch, tmp_path):
    monkeypatch.setattr(benchmark, "__file__", str(tmp_path / "app" / "rag" / "benchmark.py"))
    monkeypatch.setattr(
        "sys.argv", ["benchmark", "sample", "--local", str(repo.repository), "--strict"]
    )
    benchmark.main()
    report = json.loads(next((tmp_path / "storage" / "retrieval").glob("*.json")).read_text())
    assert report["summary"]["after"]["recall@1"] == 1
    assert report["projects"]["sample"]["commit"] == repo.commit
    assert "return number" not in json.dumps(report)


def test_missing_label(repo):
    result = benchmark.evaluate(repo.repository, "flask")
    assert all(row["after"]["rank"] is None for row in result["rows"])


def test_semantic_and_exact(repo):
    class Encoder:
        model = "fixture"

        def embed(self, texts):
            return [
                [1.0, 0.0] if "adapters" in text or text == NAME else [0.0, 1.0] for text in texts
            ]

    hits = Retriever(repo, Encoder()).search(NAME, 5)
    assert hits[0].chunk.file_path == TARGET
    assert any("dense_rrf" in h.signals for h in hits)
