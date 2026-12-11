"""Local-only repository inspection entry point."""
import argparse
import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from app.core.exceptions import RepoPilotError
from app.repository.github import clone
from app.repository.index import RepositoryIndex


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--github")
    source.add_argument("--local", type=Path)
    parser.add_argument("--search")
    parser.add_argument("--read")
    parser.add_argument("--symbols")
    args = parser.parse_args()
    try:
        with TemporaryDirectory(prefix="repopilot-") as temp:
            repo = clone(args.github, Path(temp)) if args.github else args.local
            index = RepositoryIndex(repo)
            result = {"commit": index.commit, "file_count": len(index.files),
                      "truncated": index.truncated,
                      "languages": dict(Counter(f.language for f in index.files.values())),
                      "files": [f.model_dump() for f in index.files.values()]}
            if args.search:
                result["matches"] = [m.model_dump() for m in index.search(args.search)]
            if args.read:
                result["content"] = index.read(args.read)
            if args.symbols:
                result["symbols"] = [s.model_dump() for s in index.symbols(args.symbols)]
            print(json.dumps(result, indent=2))
    except RepoPilotError as exc:
        parser.exit(1, f"{exc.code}: {exc.public_message}\n")


if __name__ == "__main__":
    main()
