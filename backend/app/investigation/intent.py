"""Bounded lexical search over Python definitions. No external data or model."""

import ast
import math
from collections import Counter, defaultdict

from app.rag.chunker import CodeChunk
from app.rag.fields import tokens
from app.repository.priority import priority


class IntentIndex:
    def __init__(self, sources):
        self.rows = []
        self.postings = defaultdict(list)
        self.partial = False
        self.sources = sources
        for path, text in sources.items():
            try:
                root = ast.parse(text)
            except (SyntaxError, RecursionError, ValueError):
                self.partial = True
                continue
            lines = text.splitlines(keepends=True)
            path_terms = set(tokens(path))
            stack = [(root, "")]
            while stack:
                n, owner = stack.pop()
                if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                    if len(self.rows) >= 6000:
                        self.partial = True
                        return
                    start = n.lineno
                    end = min(n.end_lineno or start, start + 59)
                    # Keep headers visible even for long methods.
                    source = "".join(lines[start - 1 : end])[:5000]
                    name = set(tokens(n.name))
                    doc = set(tokens((ast.get_docstring(n, clean=False) or "")[:1200]))
                    context = set(tokens(owner))
                    body = Counter(tokens(source))
                    norm = 0.6 + sum(body.values()) / 150
                    i = len(self.rows)
                    self.rows.append((path, start, end))
                    for term in body.keys() | name | doc | context | path_terms:
                        weight = (
                            7 * (term in name)
                            + 2.2 * (term in doc)
                            + 1.3 * (term in context)
                            + 0.5 * (term in path_terms)
                            + min(body[term], 6) / norm
                        )
                        self.postings[term].append((i, weight, term in name, term in doc))
                    owner = n.name
                stack.extend((child, owner) for child in reversed(list(ast.iter_child_nodes(n))))

    def search(self, query):
        scores = Counter()
        matched = Counter()
        names = Counter()
        docs = Counter()
        terms = sorted(set(tokens(query)) & self.postings.keys())
        for term in terms:
            hits = self.postings[term]
            idf = math.log1p((len(self.rows) - len(hits) + 0.5) / (len(hits) + 0.5))
            for i, weight, n, d in hits:
                scores[i] += idf * weight / (1.8 + weight)
                matched[i] += 1
                names[i] += int(n)
                docs[i] += int(d)

        def key(i):
            path, start, _ = self.rows[i]
            value = (
                scores[i] * (1 + 0.32 * names[i] + 0.09 * docs[i]) * (0.4 + matched[i] / len(terms))
            )
            return (-value * (1 if priority(path) == 0 else 0.65), path, start)

        out = []
        for i in sorted(scores, key=key)[:12]:
            path, start, end = self.rows[i]
            rows = self.sources[path].splitlines(keepends=True)
            size = 0
            j = start - 1
            for line in rows[j:end]:
                size += len(line.encode())
                if size > 2100:
                    break
                j += 1
            if j >= start:
                out.append(CodeChunk(path, "".join(rows[start - 1 : j]), start, j))
        return out[:8]


def interleave(local, external):
    """Keep a native definition and an independent semantic candidate in view."""
    result = []
    for i in range(max(len(local), len(external))):
        for stream in (local, external):
            if i >= len(stream):
                continue
            c = stream[i]
            if any(
                c.file_path == e.file_path and e.start_line <= c.start_line <= e.end_line
                for e in result
            ):
                continue
            result.append(c)
    return result[:8]
