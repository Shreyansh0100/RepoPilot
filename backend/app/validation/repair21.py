"""Exercise the iterative graph on existing scripted repairs with separate acceptance tests."""

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.investigation.actions import Action
from app.sandbox.docker import DockerRunner
from app.validation.phase16 import Script, evaluate, make_repo
from app.validation.tasks16 import TASKS


class Guided(Script):
    async def structured(self, system, user, schema):
        if schema is not Action:
            return await super().structured(system, user, schema)
        data = json.loads(user)
        evidence = data["evidence"]
        self.ids = {e["file_path"]: e["id"] for e in evidence}
        for path, _, _ in self.task.edits:
            if path not in self.ids:
                return Action(
                    tool="read", argument=path, check="Read the source named in the issue"
                )
        return Action(
            tool="finish",
            check="Review cited edits",
            argument=self.task.issue,
            citations=[self.ids[p] for p, _, _ in self.task.edits],
            quotes=[old for _, old, _ in self.task.edits],
        )


async def run():
    with TemporaryDirectory() as tmp:
        for task in TASKS:
            repo = make_repo(task, Path(tmp))
            result = await evaluate(task, repo, DockerRunner(), False, guided=Guided(task))
            print(task.name, result["status"], result["acceptance"], flush=True)
            if result["failed_checks"]:
                raise SystemExit(result["failed_checks"])


if __name__ == "__main__":
    asyncio.run(run())
