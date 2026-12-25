"""Small in-memory fielded BM25 index. No providers or evaluation data."""
import math
import re
from collections import Counter, defaultdict

from app.rag.ranking import NOISE, WORD, parts
from app.repository.priority import priority

IGNORE = NOISE | {"we", "be", "by", "that", "at", "from", "when", "which", "it", "with", "into", "on", "as", "an", "its", "my", "using"}
# Common abbreviations in code identifiers. No repository-specific aliases.
ALIASES = {
    "param": "parameter", "arg": "argument", "auth": "authentication", "config": "configuration",
    "dir": "directory", "env": "environment", "len": "length", "err": "error", "dict": "dictionary",
    "num": "number", "init": "initialize", "req": "request", "resp": "response", "msg": "message",
    "attr": "attribute", "max": "maximum", "min": "minimum", "str": "string", "sync": "synchronous",
    "async_": "asynchronous", "ref": "reference", "obj": "object",
}
ALIASES["async"] = ALIASES.pop("async_")


def tokens(text):
    for word in WORD.findall(text):
        for term in parts(word):
            if len(term) < 2 or (term in IGNORE and term not in {"async", "return"}):
                continue
            if len(term) > 4 and term.endswith("ies"):
                term = term[:-3] + "y"
            elif len(term) > 3 and term.endswith("s") and not term.endswith(("us", "ss", "is")):
                term = term[:-1]
            term = ALIASES.get(term, term)
            # Normalize common verb forms including validate/validated/validating.
            if len(term) > 5:
                term = re.sub(r"(?:ing|ed)$", "", term)
                if len(term) > 4:
                    term = term.removesuffix("e")
            yield term


class FieldIndex:
    def __init__(self, chunks, symbols):
        self.postings = defaultdict(list)
        self.size = len(chunks)
        for i, chunk in enumerate(chunks):
            symbol = symbols.get(i)
            name = set(tokens(symbol.name)) if symbol else set()
            owner = set(tokens(symbol.owner)) if symbol else set()
            path = set(tokens(chunk.file_path))
            body = Counter(tokens(chunk.content))
            lead = set(tokens(chunk.content[:420])) if symbol else set()
            norm = 0.45 + 0.55 * sum(body.values()) / 100
            for term in sorted(name | owner | path | body.keys()):
                weight = min(body[term], 8) / norm
                weight += 8 * (term in name) + 2 * (term in owner)
                weight += 1.5 * (term in lead) + 0.6 * (term in path)
                self.postings[term].append((i, weight, term in name))
        self.symbols = symbols
        self.chunks = chunks

    def score(self, query):
        scores = defaultdict(float)
        matched = Counter()
        names = Counter()
        terms = sorted(set(tokens(query)) & self.postings.keys())
        for term in terms:
            rows = self.postings[term]
            idf = math.log1p((self.size - len(rows) + 0.5) / (len(rows) + 0.5))
            for i, weight, in_name in rows:
                scores[i] += idf * 2.4 * weight / (1.4 + weight)
                matched[i] += 1
                names[i] += int(in_name)
        for i in scores:
            source = priority(self.chunks[i].file_path) == 0
            scores[i] *= (0.45 + 0.55 * matched[i] / len(terms))
            scores[i] *= 1 + 0.38 * min(names[i], 3) + 0.35 * (i in self.symbols)
            scores[i] *= 1 if source else 0.55
        peak = max(scores.values(), default=1)
        return {i: 0.83 * value / peak for i, value in scores.items()}


def candidates(index, issue, query):
    """Fuse distinct searches. Preserve explicit symbols before dense reranking."""
    pool = {}
    for text in dict.fromkeys((issue, query)):
        hits = index.search(text, 20)
        terms = set(tokens(text))
        weight = 1.0 if text == issue else 0.85
        for position, hit in enumerate(hits):
            score = 1 / (10 + position) + 0.16 * hit.score / hits[0].score
            if "definition" in hit.signals:
                score += 0.24
            if hit.symbol:
                names = set(tokens(hit.symbol))
                common = names & terms
                if "definition" not in hit.signals:
                    score += 0.09 * hit.signals.get("field_bm25", 0)
                    if "definition_words" in hit.signals and len(terms) > len(names) + 1:
                        score -= 0.08
                score += 0.095 * len(common) / math.sqrt(1 + len(names))
                if (
                    text.lower().startswith(("check ", "whether ", "is ", "can "))
                    and hit.symbol.startswith(("is_", "has_", "can_", "should_"))
                    and common
                ):
                    score += 0.14
            if "path" in hit.signals:
                score += 0.4
            pool[hit.chunk] = pool.get(hit.chunk, 0) + weight * score
    return pool
