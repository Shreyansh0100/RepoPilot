"""Find natural split points without importing repository code."""

import ast


def boundaries(path: str, text: str) -> list[int]:
    """Return zero-based offsets of Python definitions, including decorators."""
    if not path.endswith((".py", ".pyi")):
        return []
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return []
    return sorted(
        {
            min([node.lineno, *(d.lineno for d in node.decorator_list)]) - 1
            for node in ast.walk(tree)
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        }
    )
