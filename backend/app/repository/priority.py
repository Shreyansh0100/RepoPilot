"""Order repository candidates under fixed indexing budgets."""

from pathlib import PurePosixPath


def priority(path: str) -> int:
    parts = PurePosixPath(path)
    if (
        any(
            p in {"tests", "test", "docs", "docs_src", "examples", "benchmarks", "fixtures"}
            for p in parts.parts
        )
        or parts.name.startswith("test_")
        or parts.name.endswith("_test.py")
    ):
        return 2
    if parts.suffix in {
        ".py",
        ".pyi",
        ".go",
        ".rs",
        ".java",
        ".js",
        ".ts",
        ".tsx",
        ".jsx",
        ".c",
        ".cpp",
        ".h",
    }:
        return 0
    return 1
