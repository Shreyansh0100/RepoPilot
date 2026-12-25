"""Container entry point. Read one snapshot and run one pytest invocation."""

import json
import os
import sys
import tempfile
from pathlib import Path

import pytest


class Outcomes:
    passed = 0
    failed = 0
    errors = 0

    def pytest_runtest_logreport(self, report):
        if report.when == "call":
            self.passed += int(report.passed)
            self.failed += int(report.failed)
        elif report.failed:
            self.errors += 1


def main():
    data = json.load(sys.stdin)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, text in data["files"].items():
            if not name.endswith(".py") or any(p in {"", ".", ".."} for p in name.split("/")):
                return 23
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("x", encoding="utf-8") as file:
                file.write(text)
        args = ["-q", "-p", "no:cacheprovider", "--tb=short", "--disable-warnings", "-s"]
        if data["test"] is not None:
            path = root / "_repopilot_regression.py"
            with path.open("x", encoding="utf-8") as file:
                file.write(data["test"])
            args.extend(["--noconftest", str(path)])
        else:
            args.append(str(root))
        os.chdir(root)
        sys.path[:0] = [str(root), str(root / "src")]
        outcomes = Outcomes()
        code = pytest.main(args, plugins=[outcomes])
        if code == 0 and outcomes.passed:
            return 0
        if code == 1 and outcomes.failed and not outcomes.errors:
            return 10
        return 11


if __name__ == "__main__":
    raise SystemExit(main())
