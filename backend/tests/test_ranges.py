import json
from dataclasses import asdict
from types import SimpleNamespace

import pytest

from app.investigation.actions import Action, declarations, decode
from app.investigation.citations import extract, unseen
from app.investigation.loop import investigate
from app.rag.chunker import CodeChunk
from app.validation.phase21 import snapshot

ROW = {
    "id": 1,
    "file_path": "sample.py",
    "start_line": 9,
    "end_line": 11,
    "content": "def process_item():\r\n    return True\r\n\n",
}


def span(i=1, a=9, b=9):
    return {"id": i, "start": a, "end": b}


def call(*ranges):
    return decode(
        SimpleNamespace(
            function_calls=[
                SimpleNamespace(
                    name="finish",
                    args={
                        "argument": "Use process_item",
                        "check": "confirm",
                        "spans": list(ranges),
                    },
                )
            ]
        )
    )


def test_contract():
    schema = next(i for i in declarations() if i.name == "finish").parameters_json_schema
    assert "spans" in schema["required"] and "quotes" not in schema["properties"]
    assert extract(call(span(1.0, 9.0, 10.0)).spans, [ROW]) == {1: ROW["content"][:-1]}


@pytest.mark.parametrize(
    ("values", "reason"),
    [
        ([], "expected_1_to_6_ranges"),
        ([span(2)], "unknown_id"),
        ([span(), span()], "duplicate_id"),
        ([span(1, 8, 10)], "outside_excerpt"),
        ([span(1, 10, 9)], "outside_excerpt"),
        ([span(1, 11, 11)], "insufficient_text"),
        ([span(True)], "integer_required"),
        ([{"id": 1}], "expected_id_start_end"),
    ],
)
def test_reject(values, reason):
    with pytest.raises(ValueError, match=reason):
        extract(values, [ROW])


def test_split():
    chunks = [CodeChunk("sample.py", "".join(f"line {n}\n" for n in range(7, 14)), 7, 13)]
    items = [ROW]
    for c in unseen(chunks * 2, items):
        items.append(asdict(c))
    assert [(e["start_line"], e["end_line"]) for e in items] == [(9, 11), (7, 8), (12, 13)]


async def test_pinned_langchain_repair():
    repo, _ = snapshot("langchain_core")
    path = "langchain_core/messages/utils.py"
    line = repo.read(path).splitlines(keepends=True)[1190]
    assert "def trim_messages(" in line

    class Model:
        async def structured(self, system, user, schema):
            data = json.loads(user)
            if not data["history"]:
                return Action(tool="read", argument=path, line=1191, check="inspect")
            assert data["evidence"][0]["content"].startswith("1191|")
            if "citation_feedback" not in data:
                return call(span(1, 1, 1))
            assert data["citation_feedback"]["reason"] == "outside_excerpt"
            assert {d.name for d in declarations()} == {"finish", "abstain"}
            return call(span(1, 1191, 1191)).model_copy(update={"argument": "Use trim_messages"})

    result = await investigate(
        repo, {"issue": "Trim history", "plan": {"query": "trim"}}, Model(), 8000
    )
    assert result["investigation"]["quotes"] == {1: line}
    assert result["investigation"]["decisions"] == 3


async def test_fifth_decision_can_be_repaired():
    repo, _ = snapshot("tiktoken")

    class Model:
        async def structured(self, system, user, schema):
            data = json.loads(user)
            n = len(data["history"])
            if n == 0:
                return Action(tool="read", argument="tiktoken/core.py", line=1, check="source")
            if n < 4:
                return Action(
                    tool="files", argument=["core", "load", "registry"][n - 1], check="paths"
                )
            assert {d.name for d in declarations()} == {"finish", "abstain"}
            if n == 4:
                return call(span(99))
            return call(span(1, 1, 3)).model_copy(update={"argument": "Inspect imports"})

    r = await investigate(repo, {"issue": "inspect", "plan": {"query": "inspect"}}, Model(), 8000)
    assert r["investigation"]["stop"] == "cited" and r["investigation"]["decisions"] == 6


@pytest.mark.parametrize("first,last", [(1191, 1233), (1192, 1210), (1234, 1269)])
def test_long_source_selection(first, last):
    repo, _ = snapshot("langchain_core")
    path = "langchain_core/messages/utils.py"
    lines = repo.read(path).splitlines(keepends=True)
    lo, hi = (1191, 1233) if first < 1234 else (1234, 1269)
    item = dict(
        ROW, file_path=path, start_line=lo, end_line=hi, content="".join(lines[lo - 1 : hi])
    )
    assert extract([span(1, first, last)], [item]) == {1: "".join(lines[first - 1 : last])}
    with pytest.raises(ValueError, match="outside_excerpt"):
        extract([span(1, first, hi + 1)], [item])


def test_combined_citation_budget():
    rows = [dict(ROW, id=i, end_line=9, content="é" * 3000) for i in (1, 2)]
    assert len(extract([span(), span(2)], rows)) == 2
    rows[1]["content"] += "a"
    with pytest.raises(ValueError, match="citation_budget_exceeded"):
        extract([span(), span(2)], rows)


async def test_wide_selection_finishes_without_repair():
    repo, _ = snapshot("langchain_core")
    path = "langchain_core/messages/utils.py"

    class Model:
        async def structured(self, system, user, schema):
            data = json.loads(user)
            if not data["history"]:
                return Action(tool="read", argument=path, line=1191, check="inspect")
            return call(span(1, 1191, 1210)).model_copy(update={"argument": "Use trim_messages"})

    result = await investigate(
        repo, {"issue": "Trim history", "plan": {"query": "trim"}}, Model(), 8000
    )
    report = result["investigation"]
    assert report["stop"] == "cited"
    assert report["decisions"] == 2
    assert report["citation_failures"] == []
    assert report["quotes"][1] == "".join(repo.read(path).splitlines(keepends=True)[1190:1210])
