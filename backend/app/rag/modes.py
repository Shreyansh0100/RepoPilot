"""Cumulative retrieval capabilities shared by the CLI, graph and workspace."""

import os

DEFAULT = "v10"
MCP = frozenset({"v19"})
PROSE = MCP | {"v18"}
ANCHORS = PROSE | {"v15"}
RELATIONS = ANCHORS | {"v14"}
HYBRID = RELATIONS | {"v12"}
FIELDS = HYBRID | {"v11"}


def configured() -> str:
    return os.getenv("REPOPILOT_RETRIEVAL", DEFAULT)


def uses_prose() -> bool:
    return configured() in PROSE
