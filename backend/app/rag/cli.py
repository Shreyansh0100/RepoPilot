"""Search committed code offline. Each remote feature requires a separate opt-in."""

import argparse
import asyncio
import json
import os
import sqlite3
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from app.core.config import get_settings
from app.core.exceptions import RepoPilotError
from app.llm.factory import create_encoder, create_provider
from app.rag.answer import generate
from app.rag.retriever import Retriever
from app.repository.github import clone
from app.repository.index import RepositoryIndex


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--local", type=Path)
    source.add_argument("--github")
    parser.add_argument("question")
    parser.add_argument("-k", type=int, default=5)
    parser.add_argument(
        "--semantic",
        action="store_true",
        help="Send indexed files and query to the selected embedding provider",
    )
    parser.add_argument(
        "--cache", type=Path, help="Trusted private SQLite path for document vectors"
    )
    parser.add_argument("--local-cache", type=Path, help="Private local-model vector cache")
    parser.add_argument(
        "--answer",
        action="store_true",
        help="Send question and selected excerpts to the selected chat provider",
    )
    args = parser.parse_args()
    if not args.question.strip() or len(args.question) > 500 or not 1 <= args.k <= 20:
        parser.error("Use 1–500 characters and k between 1 and 20")
    if args.cache and not args.semantic:
        parser.error("--cache requires --semantic")
    try:
        with TemporaryDirectory(prefix="repopilot-") as temp:
            repo = clone(args.github, Path(temp)) if args.github else args.local
            encoder = create_encoder(get_settings()) if args.semantic else None
            source_index = RepositoryIndex(repo)
            if os.getenv("REPOPILOT_RETRIEVAL") in {"v18", "v19"}:
                from app.rag.shortlist import focus

                source_index = focus(source_index, args.question)
            search = Retriever(source_index, encoder, args.cache, semantic_cache=args.local_cache)
            hits = search.search(args.question, args.k)
            output: dict = {
                "commit": search.commit,
                "truncated": search.truncated,
                "skipped": search.skipped,
                "chunks": len(search.chunks),
                "ranking": "code-aware-v1" if search.mode == "v10" else search.mode,
                **({"grepai": search.mcp} if search.mcp else {}),
                "mode": "hybrid" if encoder or search.mcp.get("status") == "used" or (
                    search.hybrid and (search.hybrid.dense_queries or search.hybrid.cross_queries)
                ) else "tfidf",
                **(search.hybrid.telemetry() if search.hybrid else {}),
                **({"graph": search.relations.last} if search.relations else {}),
                "results": [{"id": i, **asdict(hit)} for i, hit in enumerate(hits, 1)],
            }
            if args.answer:
                settings = get_settings()
                output["response"] = asyncio.run(
                    generate(
                        args.question, hits, create_provider(settings), settings.llm_context_budget
                    )
                ).model_dump()
            print(json.dumps(output, indent=2))
    except RepoPilotError as exc:
        parser.exit(1, f"{exc.code}: {exc.public_message}\n")
    except sqlite3.Error:
        parser.exit(1, "Cannot use embedding cache. Check the private SQLite path.\n")


if __name__ == "__main__":
    main()
