"""Manage local RepoPilot run history. Destructive commands require --confirm."""

import argparse
import json
from uuid import UUID

from app.core.exceptions import RepoPilotError
from app.memory.config import MemoryConfig, initialize
from app.memory.store import Store


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in (
        "init",
        "migrate",
        "health",
        "list",
        "latest",
        "show",
        "delete",
        "prune",
        "recover",
    ):
        sub = commands.add_parser(name)
        if name in {"delete", "show"}:
            sub.add_argument("id", type=UUID)
        if name == "prune":
            sub.add_argument("--days", type=int, required=True)
        if name == "list":
            sub.add_argument(
                "--limit", type=int, default=10, choices=range(1, 101), metavar="1-100"
            )
        if name in {"delete", "prune", "recover"}:
            sub.add_argument("--confirm", action="store_true", required=True)
    args = parser.parse_args()
    action = args.command
    if action == "init":
        print("Created .env.phase7" if initialize() else "Keeping existing .env.phase7")
        return
    try:
        store = Store(MemoryConfig())
        result: object
        if action == "migrate":
            store.migrate()
            result = store.health()
        elif action == "health":
            result = store.health()
        elif action == "list":
            result = store.recent(args.limit)
        elif action == "latest":
            rows = store.recent(1)
            result = store.detail(rows[0]["id"]) if rows else {}
        elif action == "show":
            result = store.detail(args.id)
        elif action == "delete":
            result = {"deleted": store.delete(args.id)}
        elif action == "recover":
            result = {"interrupted": store.recover()}
        else:
            if args.days < 1:
                parser.error("Minimum retention is one day.")
            result = {"deleted": store.prune(args.days)}
        print(json.dumps(result, default=str, indent=2))
    except RepoPilotError as exc:
        parser.exit(1, exc.public_message + "\n")


if __name__ == "__main__":
    main()
