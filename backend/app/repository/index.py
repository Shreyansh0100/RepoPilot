"""Read immutable Git objects, never materializing repository-controlled paths."""

import ast
from pathlib import Path, PurePosixPath

from pydantic import BaseModel

from app.core.exceptions import ResourceNotFound, ValidationError
from app.repository.github import git

LANGUAGES = {
    ".py": "Python",
    ".js": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TSX",
    ".jsx": "JSX",
    ".java": "Java",
    ".go": "Go",
    ".rs": "Rust",
    ".cpp": "C++",
    ".c": "C",
    ".h": "C/C++",
    ".md": "Markdown",
    ".json": "JSON",
    ".toml": "TOML",
    ".yaml": "YAML",
    ".yml": "YAML",
    ".sql": "SQL",
}
SKIP = {"node_modules", "vendor", "dist", "build", ".git", ".venv", "__pycache__"}


class FileEntry(BaseModel):
    path: str
    oid: str
    size: int
    language: str


class Symbol(BaseModel):
    name: str
    kind: str
    line: int
    end_line: int


class Match(BaseModel):
    path: str
    line: int
    text: str


class RepositoryIndex:
    def __init__(self, repository: Path, *, legacy_limits: bool = False, focus: str = ""):
        self.repository = repository.resolve()
        self.commit = (
            git(["rev-parse", "--verify", "HEAD^{commit}"], self.repository).decode().strip()
        )
        self.files: dict[str, FileEntry] = {}
        self.truncated = False
        raw = git(["ls-tree", "-r", "-l", "-z", self.commit], self.repository)
        records = raw.split(b"\0")
        if focus:
            from app.rag.workspace import path_order

            records.sort(
                key=lambda r: path_order(r.partition(b"\t")[2].decode(errors="replace"), focus)
            )
        elif not legacy_limits and len(records) > 5001:
            # Keep the metadata cap, but avoid exhausting it on translated docs.
            from app.repository.priority import priority

            records.sort(key=lambda r: priority(r.partition(b"\t")[2].decode(errors="replace")))
        for record in records:
            if not record:
                continue
            metadata, name = record.split(b"\t", 1)
            mode, kind, oid, size = metadata.decode().split()
            path = name.decode("utf-8", errors="replace")
            parts = PurePosixPath(path).parts
            if (
                mode not in {"100644", "100755"}
                or kind != "blob"
                or any(p in SKIP or p.startswith(".env") for p in parts)
                or PurePosixPath(path).suffix.lower() in {".pem", ".key", ".p12"}
                or "\ufffd" in path
                or any(ord(c) < 32 for c in path)
            ):
                continue
            limit = 512_000 if not legacy_limits and path.endswith((".py", ".pyi")) else 256_000
            if int(size) > limit:
                if not legacy_limits:
                    self.truncated = True
                continue
            if len(self.files) >= (25000 if focus else 5000):
                self.truncated = True
                break
            self.files[path] = FileEntry(
                path=path,
                oid=oid,
                size=int(size),
                language=LANGUAGES.get(PurePosixPath(path).suffix.lower(), "Other"),
            )

    def prefetch(self, budget):
        """Read the same bounded blob window as the retriever in one Git subprocess."""
        from io import BytesIO

        selected = []
        for entry in self.files.values():
            if entry.size <= budget:
                selected.append(entry)
                budget -= entry.size
        if not selected:
            return
        data = BytesIO(
            git(
                ["cat-file", "--batch"],
                self.repository,
                timeout=60,
                payload="".join(e.oid + "\n" for e in selected).encode(),
            )
        )
        blobs = {}
        for entry in selected:
            if data.readline().split() != [entry.oid.encode(), b"blob", str(entry.size).encode()]:
                raise ValidationError()
            blobs[entry.oid] = data.read(entry.size)
            if data.read(1) != b"\n":
                raise ValidationError()
        self._blobs = blobs

    def read(self, path: str) -> str:
        entry = self.files.get(path)
        if entry is None:
            raise ResourceNotFound()
        raw = getattr(self, "_blobs", {}).get(entry.oid)
        if raw is None:
            raw = git(["cat-file", "blob", entry.oid], self.repository)
        if b"\0" in raw:
            raise ValidationError("Binary file")
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValidationError("Unsupported encoding") from exc

    def symbols(self, path: str) -> list[Symbol]:
        if not path.endswith(".py"):
            return []
        try:
            tree = ast.parse(self.read(path))
        except (SyntaxError, RecursionError, ValueError):
            return []
        return [
            Symbol(
                name=node.name,
                kind=type(node).__name__,
                line=node.lineno,
                end_line=node.end_lineno or node.lineno,
            )
            for node in ast.walk(tree)
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        ][:1000]

    def search(self, query: str, limit: int = 50) -> list[Match]:
        if not query.strip() or len(query) > 200 or not 1 <= limit <= 100:
            raise ValidationError()
        results = []
        budget = 2_000_000
        for entry in self.files.values():
            if entry.size > budget:
                break
            budget -= entry.size
            try:
                content = self.read(entry.path)
            except ValidationError:
                continue
            for line, text in enumerate(content.splitlines(), 1):
                if query.casefold() in text.casefold():
                    results.append(Match(path=entry.path, line=line, text=text[:500]))
                    if len(results) == limit:
                        return results
        return results
