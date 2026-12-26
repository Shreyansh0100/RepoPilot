import json
from types import SimpleNamespace

import pytest

from app.agents.testing_agent import prepare
from app.graph.workflow import run_workflow
from app.investigation.target import Location, Target, resolve
from app.studio.demo import ISSUE, SOURCE, Example


def repo():
    texts = {
        "src/sessions.py": SOURCE,
        "src/policy.py": "def expiration_boundary(now,expires_at):\n    return now <= expires_at\n",
    }
    return SimpleNamespace(
        files={p: SimpleNamespace(size=len(t)) for p, t in texts.items()},
        read=texts.__getitem__,
        commit="a" * 40,
        truncated=False,
        prefetch=lambda _: None,
    )


class Agent(Example):
    def __init__(self, decision="selected"):
        super().__init__()
        self.decision = decision

    async def structured(self, system, user, schema):
        if schema is Location:
            e = json.loads(user)["evidence"]
            i = (
                next((v["id"] for v in e if v["file_path"] == "src/policy.py"), 0)
                if self.decision == "alternative"
                else 1
            )
            return Location(
                decision=self.decision,
                reason="The expiry check accepts equality.",
                source_id=i,
                quote="return now <= expires_at",
            )
        return await super().structured(system, user, schema)


async def run(agent, selection="is_session_valid", commit=""):
    return await run_workflow(
        repo(),
        ISSUE + " Check expiration boundary.",
        agent,
        search_options={"target": Target(path="sessions.py", selection=selection, commit=commit)},
    )


@pytest.mark.parametrize(
    "selection", ["7", "7-7", "is_session_valid()", "    return now <= expires_at"]
)
async def test_correct(selection):
    r = await run(Agent(), selection)
    assert r["status"] == "proposal_ready" and r["verification"] == "unexecuted"
    assert r["attempts"] == 2
    assert prepare(r, repo())[1] == {"src/sessions.py": SOURCE.replace("<=", "<")}


async def test_wrong():
    r = await run(Agent("alternative"))
    assert r["alternative"]["path"] == "src/policy.py"
    assert r["alternative"]["commit"] == repo().commit
    assert "solution" not in r["trace"] and not r.get("diff")


async def test_stale():
    r = await run(Agent(), commit="b" * 40)
    assert r["status"] == "needs_human_review" and r["attempts"] == 0


async def test_uncertain():
    r = await run(Agent("uncertain"))
    assert "solution" not in r["trace"] and "alternative" not in r


async def test_escape():
    r = await run(Agent())
    r["finding"]["citations"].append(2)
    r["proposal"]["edits"][0]["source_id"] = 2
    with pytest.raises(ValueError, match="selected range"):
        prepare(r, repo())


@pytest.mark.parametrize(
    "selection", ["unknown", "0", "1-999", "2-1", "   ", "return now <= expires_at"]
)
async def test_invalid(selection):
    r = await run(Agent(), selection)
    assert "solution" not in r["trace"]


def test_ambiguous():
    src = "class A:\n    def f(self):pass\nclass B:\n    def f(self):pass"
    with pytest.raises(ValueError):
        resolve(src, "f")
    assert resolve(src, "B.f")[:2] == (4, 4)
