"""Read only Git blobs. Treat external tools as locators, never as source."""

import ast
import subprocess
from copy import copy
from functools import cached_property

from app.core.exceptions import RepoPilotError
from app.rag import grepai_index, grepai_mcp
from app.rag.chunker import CodeChunk, CodeChunker
from app.rag.fields import tokens
from app.rag.grepai import evidence, field
from app.rag.ranking import definitions
from app.rag.relationships import Graph
from app.repository.priority import priority

LIMIT = 5_000_000


def paths(repo, issue):
    words = set(tokens(issue))
    return sorted(
        (
            p
            for p in repo.files
            if p.endswith((".py", ".pyi"))
            and len(p) <= 300
            and p.isprintable()
            and not any(x.startswith(".") for x in p.split("/"))
        ),
        key=lambda p: (-len(words.intersection(tokens(p))), priority(p), p),
    )


def locations(data, kind):
    """Extract only the relevant endpoint of a trace. Unknown formats yield no evidence."""
    side = "caller" if kind == "callers" else "callee"
    pending = [data]
    for _ in range(200):
        if not pending:
            break
        item = pending.pop()
        if isinstance(item, list):
            pending.extend(reversed(item[:20]))
        elif isinstance(item, dict):
            if side in item:
                pending.append(item[side])
                continue
            path = field(item, "file_path", "file", "path", "FilePath", "filePath")
            line = field(
                item, "line", "start_line", "line_number", "startLine", "StartLine", "Line"
            )
            if isinstance(path, str) and type(line) is int:
                yield {"file_path": path, "start_line": line, "end_line": line}
            for k in (kind, "results", "result", "items", "symbol", "data", "location"):
                if k in item:
                    pending.append(item[k])


class Toolkit:
    def __init__(self, repo, issue, *, optimized=True, external=True):
        self.optimized = optimized
        self.external = external
        self.repo = copy(repo)
        self.repo.files = {p: repo.files[p] for p in paths(repo, issue)}
        self.partial = repo.truncated
        self.sources = {}
        self.loaded = False
        self.issue = issue

    def load(self):
        if self.loaded:
            return
        remaining = LIMIT
        self.repo.prefetch(remaining)
        for p, e in self.repo.files.items():
            if e.size > remaining:
                self.partial = True
                continue
            remaining -= e.size
            try:
                self.sources[p] = self.repo.read(p)
            except RepoPilotError:
                self.partial = True
        self.loaded = True

    @cached_property
    def chunks(self):
        self.load()
        result = []
        for p, text in self.sources.items():
            result.extend(CodeChunker().chunk_file(p, text))
            if len(result) >= 3000:
                self.partial = True
                break
        return result[:3000]

    @cached_property
    def graph(self):
        graph = Graph(self.chunks, self.sources)
        self.partial |= bool(graph.bad or graph.partial)
        return graph

    def span(self, p, line, count=20):
        text = self.sources[p] if p in self.sources else self.repo.read(p)
        lines = text.splitlines(keepends=True)
        if not 1 <= line <= len(lines):
            return []
        end = line - 1
        size = 0
        for row in lines[end : end + count]:
            size += len(row.encode())
            if size > 2000:
                break
            end += 1
        if end < line:
            return []
        return [CodeChunk(p, "".join(lines[line - 1 : end]), line, end)]

    @cached_property
    def intent(self):
        from app.investigation.intent import IntentIndex

        self.load()
        index = IntentIndex(self.sources)
        self.partial |= index.partial
        return index

    def remote(self, kind, arg):
        if not self.external:
            return [], "offline"
        try:
            root, manifest = grepai_index.ready(self.repo.commit)
            rows = (
                grepai_mcp.search(root, arg)
                if kind == "search"
                else list(locations(grepai_mcp.trace(root, kind, arg), kind))
            )
            return [h.chunk for h in evidence(self.repo, root, manifest["files"], rows, arg)], "mcp"
        except (
            OSError,
            ValueError,
            KeyError,
            AttributeError,
            IndexError,
            TypeError,
            StopIteration,
            RuntimeError,
            RepoPilotError,
            subprocess.SubprocessError,
        ):
            return [], "unavailable"

    def symbol_context(self, name):
        """Locate declared names and possible uses. A name match is not proof of binding."""
        self.load()
        defs = []
        calls = []
        words = set(tokens(self.issue))
        for path, src in self.sources.items():
            if name not in src:
                continue
            try:
                tree = ast.parse(src)
            except (SyntaxError, RecursionError, ValueError):
                continue
            lines = src.splitlines()
            pending = [(tree, "", 0)]
            related = {}
            while pending:
                node, owner, scope = pending.pop()
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    owner = node.name
                    scope = node.lineno
                    if owner == name and len(defs) < 4:
                        defs.extend(
                            self.span(
                                path,
                                node.lineno,
                                min(14, (node.end_lineno or node.lineno) - node.lineno + 1),
                            )
                        )
                elif isinstance(node, ast.Call) and owner != name:
                    fn = node.func
                    called = getattr(fn, "id", getattr(fn, "attr", ""))
                    if called and called != name and words.intersection(tokens(called)):
                        related.setdefault(scope, []).append(
                            (node.lineno, len(words.intersection(tokens(called))))
                        )
                    if called == name and len(calls) < 80:
                        line = node.lineno
                        near = " ".join(lines[max(0, line - 6) : line + 42])[:5000]
                        score = len(words.intersection(tokens(near)))
                        calls.append((-score, priority(path), path, line, scope, related))
                pending.extend((child, owner, scope) for child in ast.iter_child_nodes(node))
        if not defs:
            return []
        # Multiple definitions are ambiguous. Let the model inspect alternatives.
        if len(defs) > 1:
            return defs
        ranked = []
        for score, order, path, line, scope, related in calls:
            later = [
                (-overlap, n) for n, overlap in related.get(scope, []) if line < n <= line + 400
            ]
            boost, follow = min(later, default=(0, 0))
            ranked.append((score + boost * 3, order, path, line, follow))
        for _, _, path, line, follow in sorted(ranked)[:3]:
            defs.extend(self.span(path, max(1, line - 1), 15))
            if follow >= line + 14:
                defs.extend(self.span(path, follow - 1, 8))
        return defs

    def execute(self, a):
        kind, arg = a.tool, a.argument
        if kind == "files":
            matches = [p for p in self.repo.files if arg == "." or arg.casefold() in p.casefold()]
            return [], "paths", matches[:20]
        if kind in {"read", "imports"}:
            if arg not in self.repo.files:
                return [], "unknown_path", []
            if kind == "read":
                return self.span(arg, a.line, 40), "git", []
            tree = ast.parse(self.repo.read(arg))
            rows = []
            for n in ast.walk(tree):
                if isinstance(n, (ast.Import, ast.ImportFrom)):
                    rows.extend(self.span(arg, n.lineno, (n.end_lineno or n.lineno) - n.lineno + 1))
                    if len(rows) >= 12:
                        break
            return rows, "ast", []
        if kind in {"search", "definition"}:
            name = arg.removesuffix("(")
            if name.isidentifier():
                anchors = self.symbol_context(name)
                if anchors:
                    return anchors, "ast_symbol", []
        if kind in {"search", "callers", "callees"}:
            hits, route = self.remote(kind, arg)
            if self.optimized and kind == "search" and len(arg.split()) >= 2:
                from app.investigation.intent import interleave

                local = self.intent.search(arg)
                if local:
                    return interleave(local, hits), "intent+mcp" if hits else "intent/" + route, []
            if hits:
                return hits, "mcp", []
            reason = "no_verified_hits" if route == "mcp" else route
            if kind != "search":
                edges, status = self.graph.walk((kind, arg))
                return [self.chunks[i] for i, _, _ in edges[:8]], f"ast_{status}/{reason}", []
            words = set(tokens(arg))
            scored = [(len(words.intersection(tokens(c.document()))), c) for c in self.chunks]
            return (
                [c for n, c in sorted(scored, key=lambda x: -x[0])[:8] if n],
                f"lexical/{reason}",
                [],
            )
        self.load()
        found = []
        for p, text in self.sources.items():
            if kind == "definition":
                lines = (
                    i
                    for i, d in definitions(p, text).items()
                    if arg == d.name or arg == f"{d.owner}.{d.name}"
                )
            elif kind == "exact":
                lines = (i for i, row in enumerate(text.splitlines(), 1) if arg in row)
            else:
                raise ValueError("Unsupported tool")
            for i in lines:
                found.extend(self.span(p, i if kind == "definition" else max(1, i - 3)))
                if len(found) >= 8:
                    break
            if len(found) >= 8:
                break
        return found, "ast" if kind == "definition" else "git", []
