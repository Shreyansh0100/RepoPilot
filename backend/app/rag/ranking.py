"""Code-specific signals. All offsets refer to the committed source."""

import ast
import re
from collections import defaultdict
from dataclasses import dataclass

from app.rag.chunker import CodeChunk
from app.rag.embeddings import STOP
from app.repository.priority import priority

WORD = re.compile(r"[^\W\d]\w*")
SPLIT = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|_+")
NOISE = STOP | {
    "def",
    "class",
    "async",
    "return",
    "import",
    "from",
    "function",
    "method",
    "find",
    "fix",
    "py",
}


@dataclass(frozen=True)
class Definition:
    name: str
    owner: str
    line: int


def definitions(path: str, text: str) -> dict[int, Definition]:
    if not path.endswith((".py", ".pyi")):
        return {}
    try:
        tree = ast.parse(text)
    except (ValueError, SyntaxError, RecursionError):
        return {}
    result = {}
    stack = [(tree, "")]
    while stack:
        node, owner = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            result[node.lineno] = Definition(node.name, owner, node.lineno)
            owner = node.name
        stack.extend((child, owner) for child in ast.iter_child_nodes(node))
    return result


def parts(name: str) -> tuple[str, ...]:
    return tuple(p.casefold() for p in SPLIT.split(name) if p)


class CodeSignals:
    def __init__(self):
        self.words: dict[str, set[int]] = defaultdict(set)
        self.pieces = {}
        self.context = {}
        self.symbols = {}
        self.paths = defaultdict(list)

    def add(self, i: int, chunk: CodeChunk, symbol: Definition | None) -> None:
        self.paths[chunk.file_path].append(i)
        if symbol:
            self.symbols[i] = symbol
            self.pieces[i] = parts(symbol.name)
            # Prefer implementation code and a package's namesake class when
            # several definitions share a name. Explicit paths and owners win.
            self.context[i] = {}
            if priority(chunk.file_path) == 0:
                self.context[i]["source"] = 0.45
                if (
                    symbol.owner
                    and symbol.owner.casefold() in chunk.file_path.casefold().split("/")[:-1]
                ):
                    self.context[i]["package_owner"] = 0.14
        for word in set(WORD.findall(chunk.content)):
            if len(word) > 1 and word.casefold() not in NOISE:
                self.words[word.casefold()].add(i)

    def scores(self, query: str, count: int):
        raw = WORD.findall(query)
        names = {w.casefold() for w in raw if w.casefold() not in NOISE}
        # Only give strong matches to code-shaped tokens in a sentence.
        # Plain English words such as "data" should not outrank a multiword match.
        explicit = {w.casefold() for w in raw if len(parts(w)) > 1 or "_" in w}
        explicit.update(
            w.casefold()
            for w in re.findall(r"(?:[.`]|(?:def|class|method|function)\s+)(\w+)\b", query)
        )
        explicit.update(w.casefold() for w in re.findall(r"\b(\w+)\s*\(", query))
        if len(raw) == 1:
            explicit.add(raw[0].casefold())
        tokens = tuple(t for w in raw for t in parts(w))
        signals = [{} for _ in range(count)]
        for word in sorted(explicit):
            matches = self.words.get(word, ())
            if matches:
                for i in matches:
                    signals[i]["identifier"] = 0.55
        for path in re.findall(r"[\w./-]+", query):
            for i in self.paths.get(path.strip(".").removeprefix("/"), ()):
                signals[i]["path"] = 1.25
        for i, symbol in self.symbols.items():
            name = symbol.name.casefold()
            pieces = self.pieces[i]
            exact = name in explicit
            phrase = len(pieces) > 1 and any(
                tokens[j : j + len(pieces)] == pieces for j in range(len(tokens) - len(pieces) + 1)
            )
            if not exact and not phrase and name in names:
                signals[i]["word"] = 0.08
            if exact or phrase:
                signals[i].update(self.context[i])
                signals[i]["definition" if exact else "definition_words"] = 4.0 if exact else 2.4
                if symbol.owner and (symbol.owner in raw or symbol.owner.casefold() in explicit):
                    signals[i]["owner"] = 1.75
                if symbol.name in raw:
                    signals[i]["case"] = 0.1
        return signals
