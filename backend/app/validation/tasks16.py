"""Reviewed synthetic repositories. The acceptance source stays outside agent inputs."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Task:
    name: str
    issue: str
    files: dict[str, str]
    edits: tuple[tuple[str, str, str], ...]
    regression: str
    acceptance: str
    scenario: str = "clean"
    first: str = ""


TASKS = (
    Task(
        "pagination",
        "Fix page_count in pages.py and offset in cursor.py for one-based page numbers and partial final pages.",
        {
            "pages.py": "def page_count(n, size):\n    return n // size\n",
            "cursor.py": "def offset(page, size):\n    return page * size\n",
            "test_existing.py": "from pages import page_count\n\ndef test_exact():\n    assert page_count(8, 4) == 2\n",
        },
        (
            ("pages.py", "n // size", "(n + size - 1) // size"),
            ("cursor.py", "page * size", "(page - 1) * size"),
        ),
        "from pages import page_count\nfrom cursor import offset\n\ndef test_page():\n    assert page_count(7, 3) == 3\n    assert offset(1, 3) == 0",
        "from pages import page_count\nfrom cursor import offset\n\ndef test_edges():\n    assert page_count(0, 4) == 0\n    assert page_count(1, 9) == 1\n    assert offset(4, 8) == 24",
        "candidate_failed",
        "(n + size - 2) // size",
    ),
    Task(
        "cache_keys",
        "Make put in writer.py and get in reader.py use the same whitespace-trimmed case-insensitive key.",
        {
            "writer.py": "def put(cache, key, value):\n    cache[key] = value\n",
            "reader.py": "def get(cache, key):\n    return cache.get(key)\n",
            "test_existing.py": "from reader import get\n\ndef test_empty():\n    assert get({}, 'missing') is None",
        },
        (
            ("writer.py", "cache[key]", "cache[key.strip().casefold()]"),
            ("reader.py", "cache.get(key)", "cache.get(key.strip().casefold())"),
        ),
        "from reader import get\nfrom writer import put\n\ndef test_cache():\n    c = {}\n    put(c, ' A ', 8)\n    assert get(c, 'a') == 8",
        "from reader import get\nfrom writer import put\n\ndef test_unicode():\n    c = {}\n    put(c, 'Straße', False)\n    assert get(c, ' STRASSE ') is False",
    ),
    Task(
        "retry_cap",
        "In delay.py cap exponential delay at 30 seconds and preserve the initial one-second wait.",
        {
            "delay.py": "def delay(attempt):\n    return 2 ** attempt\n",
            "test_existing.py": "from delay import delay\n\ndef test_first():\n    assert delay(0) == 1",
        },
        (("delay.py", "2 ** attempt", "min(30, 2 ** attempt)"),),
        "from delay import delay\n\ndef test_cap():\n    assert delay(6) == 30",
        "from delay import delay\n\ndef test_edge():\n    assert [delay(i) for i in (2,4,5,8)] == [4,16,30,30]",
        "suite_failed",
        "30",
    ),
    Task(
        "signed_delta",
        "In delta.py return the signed difference from start to end, including decreasing counters.",
        {
            "delta.py": "def delta(start, end):\n    return abs(end - start)\n",
            "test_existing.py": "from delta import delta\n\ndef test_equal():\n    assert delta(1,1) == 0",
        },
        (("delta.py", "abs(end - start)", "end - start"),),
        "from delta import delta\n\ndef test_decrease():\n    assert delta(9, 3) == -6",
        "from delta import delta\n\ndef test_negative():\n    assert delta(-1,-11) == -10\n    assert delta(-3,2) == 5",
        "weak_regression",
        "from delta import delta\n\ndef test_increase():\n    assert delta(1, 4) == 3",
    ),
    Task(
        "negative_control",
        "Clamp percentages in limits.py to the inclusive range zero through one hundred.",
        {
            "limits.py": "def clamp(value):\n    return value\n",
            "test_existing.py": "from limits import clamp\n\ndef test_inside():\n    assert clamp(45) == 45",
        },
        (("limits.py", "return value", "return min(value, 100)"),),
        "from limits import clamp\n\ndef test_upper():\n    assert clamp(115) == 100",
        "from limits import clamp\n\ndef test_bounds():\n    assert clamp(-5) == 0\n    assert clamp(123) == 100",
        "acceptance_failed",
    ),
)
