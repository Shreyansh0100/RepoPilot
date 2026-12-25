"""Conservative navigation for explicit file locations and quoted error messages."""

import re
from collections import defaultdict
from dataclasses import dataclass

from app.rag.chunker import CodeChunk
from app.rag.fields import tokens
from app.rag.hybrid import docstring
from app.repository.priority import priority

# Parse text only. Paths never become file system operations.
LOCATION = re.compile(
    r"""(?:File\s+["']([^"'\n]{1,320}?\.pyi?)["'],\s*line\s+|"""
    r"""(?<![\w./\\-])((?:[A-Za-z]:)?[\w./\\-]+\.pyi?)(?::|#L))([1-9]\d{0,7})(?!\d)"""
)
DIAGNOSTIC = re.compile(
    r"\b(?:\w*(?:error|exception|warning)|raises?|raised|failure|message|traceback|diagnostic)\b",
    re.IGNORECASE,
)
QUOTED = re.compile(r"""(["'`])([^\n]{8,180}?)\1""")


@dataclass(frozen=True)
class Anchor:
    chunk: CodeChunk
    kind: str
    line: int


class AnchorIndex:
    """Per Retriever, read only after construction. Ambiguous matches abstain."""

    def __init__(self, chunks, hybrid=None):
        self.hybrid = hybrid
        self.paths = defaultdict(list)
        self.names = defaultdict(set)
        for c in chunks:
            if c.file_path.endswith((".py", ".pyi")):
                self.paths[c.file_path].append(c)
                self.names[c.file_path.rsplit("/", 1)[-1]].add(c.file_path)

    def resolve(self, raw):
        path = raw.replace("\\", "/").removeprefix("./")
        if ".." in path.split("/"):
            return None
        if path in self.paths and "/" in path:
            return path
        options = self.names.get(path.split("/")[-1], ())
        if not options or len(options) > 256:
            return None
        parts = path.split("/")
        scores = {}
        for p in options:
            n = 0
            for a, b in zip(reversed(parts), reversed(p.split("/")), strict=False):
                if a != b:
                    break
                n += 1
            if n >= min(2, len(parts)):
                scores[p] = n
        best = max(scores.values(), default=0)
        matches = [p for p, n in scores.items() if n == best]
        return matches[0] if len(matches) == 1 else None

    def documentation(self, text):
        # Only promote a complete, distinctive substring of a single parsed docstring.
        if not self.hybrid or len(text) < 28:
            return None
        phrase = " ".join(text.split()).casefold()
        terms = set(tokens(text))
        if len(terms) < 4:
            return None
        result = None
        checked = 0
        for i, words in enumerate(self.hybrid.docs):
            if not terms.issubset(words) or i not in self.hybrid.symbols:
                continue
            checked += 1
            if checked > 16:
                return None
            c = self.hybrid.chunks[i]
            if priority(c.file_path) != 0 or not c.file_path.endswith((".py", ".pyi")):
                continue
            if phrase in " ".join(docstring(c.content).split()).casefold():
                if result:
                    return None
                result = Anchor(c, "documentation", self.hybrid.symbols[i].line)
        return result

    def locate(self, text):
        locations = list(LOCATION.finditer(text))
        for m in reversed(locations):
            path = self.resolve(m[1] or m[2])
            line = int(m[3])
            choices = [c for c in self.paths.get(path, ()) if c.start_line <= line <= c.end_line]
            if choices:
                if len(choices) > 1 and any(c.start_line == c.end_line for c in choices):
                    continue
                chunk = max(choices, key=lambda c: min(line - c.start_line, c.end_line - line))
                return Anchor(chunk, "source_line", line)
        if locations:
            return None
        if not DIAGNOSTIC.search(text):
            return self.documentation(text)
        phrases = [m[2] for m in QUOTED.finditer(text) if len(re.findall(r"\w+", m[2])) >= 2]
        if len(phrases) != 1:
            return None if phrases else self.documentation(text)
        phrase = phrases[0]
        result = None
        for path, chunks in self.paths.items():
            if priority(path) != 0:
                continue
            for c in chunks:
                if phrase not in c.content:
                    continue
                for n, line in enumerate(c.content.splitlines(), c.start_line):
                    if phrase in line and not line.lstrip().startswith("#"):
                        if result and (result.chunk.file_path, result.line) != (path, n):
                            return None
                        result = Anchor(c, "diagnostic", n)
        return result

    def promote(self, text, hits):
        from app.rag.retriever import Hit

        anchor = self.locate(text)
        if not anchor:
            return hits
        previous = next((h for h in hits if h.chunk == anchor.chunk), None)
        signals = dict(previous.signals) if previous else {}
        score = max(1.0, hits[0].score if hits else 0) + 1
        signals[anchor.kind] = score - sum(signals.values())
        return [
            Hit(anchor.chunk, score, signals, previous.symbol if previous else None),
            *(h for h in hits if h.chunk != anchor.chunk),
        ]
