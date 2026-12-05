from pathlib import Path


def load_prompt(name: str) -> str:
    if name not in {"planner"}:
        raise ValueError("Unknown prompt")
    return (Path(__file__).parent / f"{name}.md").read_text(encoding="utf-8")
