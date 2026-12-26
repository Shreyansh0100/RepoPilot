"""Reproduce every published localization rank, ignoring hardware-specific timings."""

import json
from pathlib import Path

from app.validation.phase21 import HERE, gate, paired, suite


def stable(report):
    return {
        "manifest": report["manifest"],
        "overall": report["overall"],
        "packages": report["packages"],
        "rows": [{k: v for k, v in row.items() if not k.endswith("_ms")} for row in report["rows"]],
    }


def main():
    repos, rows, lock = suite()
    if lock != json.loads((HERE / "freeze21.json").read_text()):
        raise SystemExit("Source or question drift. Check the locked environment.")
    reference = Path(__file__).resolve().parents[3] / "docs/portfolio/phase21-results.json"
    published = json.loads(reference.read_text())
    result = paired(repos, rows)
    if stable({**result, "manifest": lock}) != stable(published) or not gate(result, lock):
        raise SystemExit("Published ranks differ. Run app.validation.phase21 and inspect the rows.")
    print("Reproduced all 32 paired ranks", result["overall"])


if __name__ == "__main__":
    main()
