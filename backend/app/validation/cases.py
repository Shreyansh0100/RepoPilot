"""Project-specific acceptance criteria for two public, read-only exercises."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Case:
    repo: str
    target: str
    symbol: str
    issue: str


CASES = {
    "sample": Case(
        "https://github.com/pypa/sampleproject",
        "src/sample/simple.py",
        "add_one",
        "Extend add_one in src/sample/simple.py to accept an optional keyword-only step=1. "
        "Return number + step. Preserve add_one(5) == 6. Change only this function. "
        "In the pytest regression import add_one from sample.simple, and check positive, zero and negative step.",
    ),
    "requests": Case(
        "https://github.com/psf/requests",
        "src/requests/utils.py",
        "get_encoding_from_headers",
        "In src/requests/utils.py, extend get_encoding_from_headers to default application/problem+json "
        "to utf-8 when charset is absent. Preserve explicit charset, application/json and text behavior. "
        "Edit only the target function. This is a proposed enhancement.",
    ),
}

ACCEPTANCE = """from sample.simple import add_one
import pytest

def test_step_contract():
    assert add_one(5) == 6
    assert add_one(5, step=3) == 8
    assert add_one(4, step=0) == 4
    assert add_one(2, step=-5) == -3
    with pytest.raises(TypeError):
        add_one(2, 4)
"""
