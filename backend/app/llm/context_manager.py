from collections.abc import Callable

from app.core.exceptions import ValidationError


def build_context(
    system: str, issue: str, snippets: list[str], budget: int, count: Callable[[str], int]
) -> str:
    base = "Issue:\n" + issue
    if count(system + base) > budget:
        raise ValidationError("Required context exceeds budget")
    for snippet in snippets:
        candidate = base + "\n\nUntrusted reference:\n" + snippet
        if count(system + candidate) <= budget:
            base = candidate
    return base
