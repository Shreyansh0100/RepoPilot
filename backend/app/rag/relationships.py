"""Bounded, lazy Python relationship index. Never execute a repository module."""

import ast
import re
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import PurePosixPath

from app.repository.priority import priority

MAX_NODES = 16000
MAX_LINKS = 48000
MAX_AST = 350000
MAX_VISITS = 256
IDENT = r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*"
PATTERNS = {
    "tests": r"(?:which tests? (?:cover|call|exercise)s?|tests? (?:for|of|calling))",
    "impact": r"(?:impact (?:of|on)|what (?:breaks|changes) if (?:i |we )?change|dependents of)",
    "bases": r"(?:bases? of|parents? of)",
    "subclasses": r"(?:subclasses of|(?:who|what|which classes) (?:extends?|inherits? from))",
    "importers": r"(?:importers of|(?:who|what|which (?:files|modules)) imports?)",
    "imports": r"(?:imports (?:of|in|from)|dependencies of)",
    "callers": r"(?:callers of|calls? to|(?:who|what|which (?:functions|methods|files)) (?:calls?|invokes?|uses?)|where is)",
    "callees": r"(?:callees of|calls (?:from|inside))",
}
KINDS = {
    "tests": ("call",),
    "impact": ("call", "inherits", "import"),
    "bases": ("inherits",),
    "subclasses": ("inherits",),
    "imports": ("import",),
    "importers": ("import",),
    "callers": ("call",),
    "callees": ("call",),
}


def intent(text):
    text = text.strip().replace("`", "")
    match = re.search(
        rf"\bwhat does\s+({IDENT})(?:\(\))?\s+(call|invoke|import|extend|inherit from)\b",
        text,
        re.IGNORECASE,
    )
    if match:
        return {"import": "imports", "extend": "bases", "inherit from": "bases"}.get(
            match[2].lower(), "callees"
        ), match[1]
    for kind, phrase in PATTERNS.items():
        match = re.search(rf"\b({kind}:|{phrase})\s*`?({IDENT})\b", text, re.IGNORECASE)
        if match:
            prefix = match[1].lower()
            if prefix == "where is" and not re.match(
                r"(?:\(\))?\s+(called|invoked|used)\b", text[match.end() :], re.IGNORECASE
            ):
                continue
            if not prefix.endswith(":") and not text[match.end(1) : match.start(2)]:
                continue
            return kind, match[2]
    return None


def module(path):
    parts = list(PurePosixPath(path).with_suffix("").parts)
    if parts[0] in {"src", "backend"} and len(parts) > 1:
        parts.pop(0)
    if parts[-1] == "__init__" and len(parts) > 1:
        parts.pop()
    return ".".join(parts)


def dotted(node):
    pieces = []
    while isinstance(node, ast.Attribute) and len(pieces) < 8:
        pieces.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        return ".".join([node.id, *reversed(pieces)])
    return ""


@dataclass(frozen=True, slots=True)
class Edge:
    source: str
    target: str
    kind: str
    site: int
    line: int


class Collector(ast.NodeVisitor):
    def __init__(self, graph, path, mod, locate):
        self.graph, self.locate = graph, locate
        self.scope = mod
        self.owner = None
        self.bindings = [{}]
        self.refs = []
        self.package = mod if path.endswith("/__init__.py") else mod.rpartition(".")[0]

    def bind(self, name, value):
        table = self.bindings[-1]
        table[name] = value if table.get(name, value) == value else None

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.bind(node.id, None)

    def ref(self, name, kind, line):
        site = self.locate(line)
        if not name or site is None or len(name) > 512:
            return
        if len(self.graph.pending) + len(self.refs) >= MAX_LINKS:
            self.graph.partial = True
            return
        self.refs.append((self.scope, name, kind, site, line, tuple(self.bindings), self.owner))

    def visit_Import(self, node):
        for item in node.names:
            root = item.name.split(".")[0]
            self.bind(item.asname or root, item.name if item.asname else root)
            self.ref(item.name, "import", node.lineno)

    def visit_ImportFrom(self, node):
        prefix = node.module or ""
        if node.level:
            bits = self.package.split(".") if self.package else []
            if node.level > len(bits):
                return
            prefix = ".".join([*bits[: len(bits) + 1 - node.level], *([prefix] if prefix else [])])
        if len(prefix) > 512:
            self.graph.partial = True
            return
        if node.module:
            self.ref(prefix, "import", node.lineno)
        for item in node.names:
            if item.name != "*":
                full = prefix + "." + item.name
                self.bind(item.asname or item.name, full)
                self.ref(full, "import", node.lineno)

    def definition(self, node):
        full = self.scope + "." + node.name
        self.bind(node.name, full)
        pos = self.locate(node.lineno)
        if pos is None or len(full) > 512 or len(self.bindings) > 16:
            self.graph.partial = True
            return
        self.graph.add(full, pos)
        previous, owner = self.scope, self.owner
        self.scope = full
        if isinstance(node, ast.ClassDef):
            for base in node.bases:
                self.ref(
                    dotted(base.value if isinstance(base, ast.Subscript) else base),
                    "inherits",
                    node.lineno,
                )
            self.owner = full
        self.bindings.append({})
        if not isinstance(node, ast.ClassDef):
            args = node.args
            for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]:
                if arg:
                    self.bind(arg.arg, None)
            params = [*args.posonlyargs, *args.args]
            if params and owner and params[0].arg in {"self", "cls"}:
                self.bindings[-1][params[0].arg] = owner
        for stmt in node.body:
            self.visit(stmt)
        self.bindings.pop()
        self.scope, self.owner = previous, owner

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = definition

    def visit_Call(self, node):
        self.ref(dotted(node.func), "call", node.lineno)
        self.generic_visit(node)

    def visit_Lambda(self, node):
        # These introduce independent binding scopes. Skip rather than misattribute calls.
        pass

    def comprehension(self, node):
        self.bindings.append({})
        for generator in node.generators:
            self.visit(generator.iter)
            self.visit(generator.target)
            for condition in generator.ifs:
                self.visit(condition)
        if isinstance(node, ast.DictComp):
            self.visit(node.key)
            self.visit(node.value)
        else:
            self.visit(node.elt)
        self.bindings.pop()

    visit_ListComp = visit_DictComp = visit_SetComp = visit_GeneratorExp = comprehension


class Graph:
    def __init__(self, chunks, sources):
        self.chunks = chunks
        self.nodes = {}
        self.exports = {}
        self.modules = set()
        self.pending = []
        self.partial = False
        self.bad = 0
        self.links = 0
        self.forward = defaultdict(list)
        self.reverse = defaultdict(list)
        groups = defaultdict(list)
        for i, c in enumerate(chunks):
            if c.file_path in sources:
                groups[c.file_path].append(i)
        remaining = MAX_AST
        for path, indices in groups.items():
            if remaining <= 0 or len(self.nodes) >= MAX_NODES:
                self.partial = True
                break
            mod = module(path)
            if len(mod) > 300 or not all(p.isidentifier() for p in mod.split(".")):
                self.bad += 1
                continue
            lines = {}
            for i in indices:
                c = chunks[i]
                for line in range(c.start_line, c.end_line + 1):
                    lines.setdefault(line, i)
            try:
                tree = ast.parse(sources[path])
                for _ in ast.walk(tree):
                    remaining -= 1
                    if remaining < 0:
                        break
                if remaining < 0:
                    self.partial = True
                    break
                self.add(mod, indices[0])
                self.modules.add(mod)
                visitor = Collector(self, path, mod, lines.get)
                visitor.visit(tree)
                for key, target in visitor.bindings[0].items():
                    if target and target != mod + "." + key and len(self.exports) < MAX_LINKS:
                        self.exports[mod + "." + key] = target
                self.pending.extend(visitor.refs)
            except (SyntaxError, ValueError, RecursionError, OverflowError):
                self.bad += 1
        self.resolve()
        self.names = defaultdict(list)
        for name, idx in self.nodes.items():
            if idx is not None:
                self.names[name.rsplit(".", 1)[-1]].append(name)

    def add(self, name, idx):
        if len(self.nodes) >= MAX_NODES:
            self.partial = True
            return
        self.nodes[name] = None if name in self.nodes else idx

    def resolve(self):
        seen = set()
        for src, raw, kind, site, line, scopes, owner in self.pending:
            dst = raw
            if kind != "import":
                root, _, tail = raw.partition(".")
                base = next((s[root] for s in reversed(scopes) if root in s), None)
                if not base:
                    continue
                if owner and base == owner + "." + root:
                    continue
                dst = base + ("." + tail if tail else "")
            for _ in range(3):
                if dst in self.nodes or dst not in self.exports:
                    break
                dst = self.exports[dst]
            if kind == "call" and dst in self.modules:
                continue
            if self.nodes.get(src) is None or self.nodes.get(dst) is None or src == dst:
                continue
            key = (src, dst, kind)
            if key in seen:
                continue
            seen.add(key)
            edge = Edge(src, dst, kind, site, line)
            self.forward[src].append(edge)
            self.reverse[dst].append(edge)
        self.links = len(seen)
        self.pending.clear()

    def walk(self, request):
        kind, label = request
        options = self.names.get(label.split(".")[-1], [])
        if label in self.nodes and self.nodes[label] is None:
            return [], "ambiguous"
        matches = [n for n in options if n == label or n.endswith("." + label)]
        if label in matches:
            matches = [label]
        if len(matches) != 1:
            return [], "ambiguous" if matches else "missing"
        start = matches[0]
        reverse = kind in {"tests", "impact", "subclasses", "importers", "callers"}
        adjacency = self.reverse if reverse else self.forward
        queue = deque([(start, [])])
        seen = {start}
        found = []
        visited = 0
        while queue and visited < MAX_VISITS:
            name, trail = queue.popleft()
            for e in adjacency.get(name, ()):
                if visited >= MAX_VISITS:
                    break
                visited += 1
                target = e.source if reverse else e.target
                if e.kind not in KINDS[kind] or target in seen:
                    continue
                seen.add(target)
                route = [*trail, e]
                if len(route) < 2 and kind in {"impact", "tests"}:
                    queue.append((target, route))
                idx = e.site if reverse else self.nodes[target]
                path = self.chunks[idx].file_path
                if kind == "tests" and not re.search(
                    r"(^|/)(tests?/|test_[^/]*\.py$|[^/]*_test\.py$)", path
                ):
                    continue
                found.append((idx, target, route))
        found.sort(key=lambda x: (len(x[2]), priority(self.chunks[x[0]].file_path), x[1]))
        unique = {}
        for idx, name, trail in found:
            unique.setdefault(idx, (idx, name, trail))
        status = "matched" if found else "unresolved"
        if visited >= MAX_VISITS or len(unique) > 8:
            status = "limited"
        return list(unique.values()), status


class Relations:
    """Retain bounded source until the first relationship query, then discard it."""

    def __init__(self, chunks):
        self.chunks = chunks
        self.sources = {}
        self.graph = None
        self.last = {}

    def expand(self, text, ranked):
        request = intent(text)
        self.last = {"status": "inactive"}
        self.support = []
        if not request:
            return []
        if self.graph is None:
            self.graph = Graph(self.chunks, self.sources)
            self.sources.clear()
        graph = self.graph
        found, status = graph.walk(request)
        positions = {c: i for i, c in enumerate(ranked)}
        found.sort(
            key=lambda x: (
                len(x[2]),
                priority(self.chunks[x[0]].file_path),
                positions.get(self.chunks[x[0]], 10000),
            )
        )
        found = found[:8]
        self.last = {
            "intent": request[0],
            "status": status,
            "nodes": len(graph.nodes),
            "edges": graph.links,
            "skipped_files": graph.bad,
            "partial": graph.partial or bool(graph.bad),
            "paths": [
                {
                    "symbol": name,
                    "file": self.chunks[idx].file_path,
                    "start": self.chunks[idx].start_line,
                    "edges": [
                        {
                            "from": e.source,
                            "to": e.target,
                            "kind": e.kind,
                            "file": self.chunks[e.site].file_path,
                            "line": e.line,
                        }
                        for e in trail
                    ],
                }
                for idx, name, trail in found
            ],
        }
        for _, _, trail in found[:3]:
            for e in trail:
                self.support.extend([self.chunks[e.site], self.chunks[graph.nodes[e.target]]])
        return [(self.chunks[i], name, len(trail)) for i, name, trail in found]

    def boost(self, query, hits):
        from app.rag.retriever import Hit

        existing = {h.chunk: h for h in hits}
        matches = self.expand(query, list(existing))
        if not matches:
            return hits
        best = max([1.0, *(h.score for h in hits)])
        result = []
        for pos, (chunk, name, hops) in enumerate(matches):
            old = existing.pop(chunk, None)
            signals = old.signals.copy() if old else {}
            score = best * (2.0 - 0.09 * pos)
            signals[f"graph_{hops}hop"] = score - sum(signals.values())
            result.append(Hit(chunk, score, signals, name))
        return [*result, *existing.values()]
