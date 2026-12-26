import itertools
import json
import subprocess
import sys

import pytest

from app.rag import grepai_index, grepai_mcp
from app.rag.grepai import evidence
from app.rag.retriever import Retriever
from app.rag.workspace import rank
from app.repository.index import RepositoryIndex

Q = "Where is the incoming request processed?"
CONFIG = """embedder:
  provider: ollama
  model: nomic-embed-text
  endpoint: http://localhost:11434
store:
  backend: gob
"""
FAKE = r"""
import json,os,sys,time
from pathlib import Path
assert 'OPENAI_API_KEY' not in os.environ
if sys.argv[1]=='init':
    Path('.grepai').mkdir()
    Path('.grepai/config.yaml').write_text(CONFIG)
elif sys.argv[1]=='index':
    assert Path('z.py').exists()
    assert not Path('tests/example.py').exists()
else:
    assert sys.argv[1]=='mcp-serve'
    for expected in ['initialize','notifications/initialized','tools/list','tools/call']:
        req=json.loads(input())
        assert req['method']==expected
        if expected=='initialize':
            result={'capabilities':{'tools':{}},'protocolVersion':'2025-06-18'}
        elif expected=='notifications/initialized':
            continue
        elif expected=='tools/list':
            result={'tools':[{'name':'grepai_search','inputSchema':{'properties':{'compact':{}}}}]}
        else:
            assert req['params']['name']=='grepai_search'
            args=req['params']['arguments']
            assert args['compact']
            if args['query']=='stall':time.sleep(5)
            if args['query']=='oversize':print('x'*2100000,flush=True)
            rows=[{'file_path':'z.py','start_line':1,'end_line':2,'content':'FAKE TEXT'}]*2
            result={'content':[{'type':'text','text':json.dumps(rows)}]}
        print(json.dumps({'jsonrpc':'2.0','method':'notifications/message'}))
        print(json.dumps({'jsonrpc':'2.0','id':req['id'],'result':result}),flush=True)
"""


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("OPENAI_API_KEY", "sentinel")
    path = tmp_path / "repo"
    path.mkdir()
    (path / "a.py").write_text("def process_request():\n    return 1\n")
    (path / "z.py").write_text("def dispatch():\n    return 2\n")
    (path / "tests").mkdir()
    (path / "tests/example.py").write_text("assert False")
    (path / ".grepai").mkdir()
    (path / ".grepai/config.yaml").write_text("ignored")
    for args in (
        ["init", "-q"],
        ["add", "."],
        ["-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-qm", "test"],
    ):
        subprocess.run(["git", *args], cwd=path, check=True)
    (path / "z.py").write_text("dirty")
    exe = tmp_path / "grepai"
    exe.write_text(f"#!{sys.executable}\nCONFIG={CONFIG!r}\n" + FAKE)
    exe.chmod(0o700)
    monkeypatch.setattr(grepai_mcp, "executable", lambda: str(exe))
    monkeypatch.setattr(grepai_index, "executable", lambda: str(exe))
    return RepositoryIndex(path)


def test_real_stdio_with_fixture_and_out_of_window_hit(repo):
    root, record = grepai_index.build(repo)
    assert len(record["files"]) == 2
    assert grepai_index.build(repo) == (root, record)
    idx = Retriever(repo, mode="v19", max_chunks=1)
    assert idx.chunks[0].file_path == "a.py"
    hits = idx.search(Q)
    assert idx.mcp["verified"] == 1
    assert len(hits) == 2
    assert "return 2" in hits[1].chunk.content
    assert hits[1].symbol == "dispatch"
    assert hits[1].signals["grepai_rank"] == 1
    workspace = rank(idx, Q, Q, 16000)
    assert workspace["retrieval"]["grepai"]["status"] == "used"
    assert any("return 2" in h["content"] for h in workspace["evidence"])
    assert rank(idx, Q, Q, 1)["evidence"] == []


def test_missing_cache(repo):
    idx = Retriever(repo, mode="v19")
    assert idx.search(Q) == Retriever(repo, mode="v18").search(Q)
    assert idx.mcp["status"] == "fallback"


@pytest.mark.parametrize(
    "query",
    ["dispatch", "Who calls process_request?", "a.py:1", "Where is process_request implemented?"],
)
def test_preserve_explicit(repo, query):
    idx = Retriever(repo, mode="v19")
    assert idx.search(query) == Retriever(repo, mode="v18").search(query)
    assert idx.mcp["status"] == "native_explicit"


@pytest.mark.parametrize(
    ("path", "start", "end"),
    [
        ("../z.py", 1, 2),
        ("/etc/passwd", 1, 2),
        ("z.py", 0, 2),
        ("z.py", 1, 3),
        ("z.py", True, 2),
        ("z.py", 2, 1),
    ],
)
def test_reject_unverified(repo, path, start, end):
    assert not evidence(
        repo,
        repo.repository,
        {"z.py": repo.files["z.py"].oid},
        [{"path": path, "start": start, "end": end}],
        Q,
    )


def test_stale_config(repo):
    root, _ = grepai_index.build(repo)
    (root / ".grepai/config.yaml").write_text(CONFIG.replace("localhost", "example.org"))
    with pytest.raises(ValueError):
        grepai_index.ready(repo.commit)


def test_bounds(repo):
    with pytest.raises(TimeoutError):
        grepai_mcp.search(repo.repository, "stall", timeout=0.3)
    with pytest.raises(ValueError):
        grepai_mcp.search(repo.repository, "oversize")


def test_decode():
    rows = [{"path": "x.py"}]
    assert grepai_mcp.decode({"structuredContent": {"results": rows}}) == rows
    with pytest.raises(ValueError):
        grepai_mcp.decode({"isError": True, "content": json.dumps(rows)})


def test_paired_gate(repo, tmp_path):
    from app.validation.compare19 import run

    labels = [[Q, "z.py", "dispatch"]]
    report = run(repo, labels, tmp_path / "missing.json")
    assert len(report["failures"]) == 2
    grepai_index.build(repo)
    report = run(repo, labels, tmp_path / "present.json")
    assert not report["failures"]
    assert report["rows"][0]["workspace"]["v19"]["rank"] <= 5


def test_blob_and_range(repo):
    root = repo.repository
    row = {"file": "z.py", "lines": "1-2"}
    assert not evidence(repo, root, {"z.py": "wrong"}, [row], Q)
    assert evidence(repo, root, {"z.py": repo.files["z.py"].oid}, [row], Q)[0].symbol == "dispatch"


def test_conservative_fusion():
    from app.rag.chunker import CodeChunk
    from app.rag.grepai import combine
    from app.rag.retriever import Hit

    hits = [Hit(CodeChunk("a.py", "pass", i, i), 1.0) for i in range(1, 31)]
    result = combine(hits[:20], [hits[29], *hits[3:18]])
    assert hits[29].chunk in [h.chunk for h in result[6:9]]
    assert {x.chunk for x in hits[:2]} <= {x.chunk for x in result[:5]}
    assert len(result) == len({x.chunk for x in result}) == 21
    assert all(a.score > b.score for a, b in itertools.pairwise(result))


@pytest.mark.parametrize(
    ("direction", "expected"), [("before", "prepare_invoice"), ("after", "archive_invoice")]
)
def test_ordering(direction, expected):
    from types import SimpleNamespace

    from app.rag.chunker import CodeChunk
    from app.rag.order_hint import ordered_call
    from app.rag.retriever import Hit

    source = """def prepare_invoice(): pass
def archive_invoice(): pass
def run_job(): pass
def worker():
    prepare_invoice()
    run_job()
    archive_invoice()
"""
    index = SimpleNamespace(source=SimpleNamespace(read=lambda _: source, files={}))
    hits = [Hit(CodeChunk("main.py", "", 1, 1), 1)]
    q = f"Where is the invoice handled {direction} executing the job?"
    assert ordered_call(index, q, hits).symbol == expected
    assert ordered_call(index, "Where is invoice handled before sleeping?", hits) is None
    source = source.replace("    run_job()", "    archive_invoice()\n    run_job()")
    assert ordered_call(index, "Process invoice before executing the job", hits) is None


def test_order_over_consensus():
    from app.rag.chunker import CodeChunk
    from app.rag.grepai import combine
    from app.rag.retriever import Hit

    first = Hit(CodeChunk("a.py", "pass", 1, 1), 1)
    proof = Hit(CodeChunk("b.py", "pass", 1, 1), 0, {"ordered_call": 1})
    assert combine([first], [first], proof)[0].chunk == proof.chunk
