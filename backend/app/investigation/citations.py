"""Pure selection over pinned excerpts. No model-provided source text."""

from app.rag.chunker import CodeChunk


def unseen(chunks, items):
    """Yield whole, non-overlapping lines while keeping existing IDs valid."""
    for c in chunks:
        rows = c.content.splitlines(keepends=True)
        if len(rows) != c.end_line - c.start_line + 1:
            continue
        spans = [(c.start_line, c.end_line)]
        for e in items:
            if e["file_path"] != c.file_path:
                continue
            a, b = e["start_line"], e["end_line"]
            spans = [
                (i, j)
                for lo, hi in spans
                for i, j in ((lo, min(hi, a - 1)), (max(lo, b + 1), hi))
                if i <= j
            ]
        for lo, hi in spans:
            text = "".join(rows[lo - c.start_line : hi - c.start_line + 1])
            if text.strip():
                yield CodeChunk(c.file_path, text, lo, hi)


def numbered(e):
    return {
        **e,
        "content": "\n".join(
            f"{i}|{row}" for i, row in enumerate(e["content"].splitlines(), e["start_line"])
        ),
    }


def extract(spans, items):
    if not 1 <= len(spans) <= 6:
        raise ValueError("expected_1_to_6_ranges")
    by_id = {e["id"]: e for e in items}
    total = 0
    quotes = {}
    for span in spans:
        if not isinstance(span, dict) or set(span) != {"id", "start", "end"}:
            raise ValueError("expected_id_start_end")
        i, lo, hi = span["id"], span["start"], span["end"]
        if any(type(x) is not int for x in (i, lo, hi)):
            raise ValueError("integer_required")
        if i in quotes:
            raise ValueError("duplicate_id")
        if i not in by_id:
            raise ValueError("unknown_id")
        e = by_id[i]
        if not e["start_line"] <= lo <= hi <= e["end_line"]:
            raise ValueError("outside_excerpt")
        rows = e["content"].splitlines(keepends=True)
        if len(rows) != e["end_line"] - e["start_line"] + 1:
            raise ValueError("inconsistent_excerpt")
        quote = "".join(rows[lo - e["start_line"] : hi - e["start_line"] + 1])
        if len(quote.strip()) < 4:
            raise ValueError("insufficient_text")
        total += len(quote.encode())
        if total > 12000:
            raise ValueError("citation_budget_exceeded")
        quotes[i] = quote
    return quotes
