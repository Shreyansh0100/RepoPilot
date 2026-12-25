from dataclasses import dataclass
from itertools import pairwise

from app.rag.parser import boundaries


@dataclass(frozen=True)
class CodeChunk:
    file_path: str
    content: str
    start_line: int
    end_line: int

    def document(self) -> str:
        return f"{self.file_path}\n{self.content}"


class CodeChunker:
    def __init__(self, max_lines: int = 60, overlap: int = 8, max_bytes: int = 4000):
        if not 0 <= overlap < max_lines or max_bytes < 4:
            raise ValueError("Invalid chunk bounds")
        self.max_lines = max_lines
        self.overlap = overlap
        self.max_bytes = max_bytes

    def chunk_file(self, file_path: str, content: str) -> list[CodeChunk]:
        lines = content.splitlines(keepends=True)
        cuts = sorted({0, *boundaries(file_path, content), len(lines)})
        chunks = []
        sizes = [len(line.encode()) for line in lines]
        for start, stop in pairwise(cuts):
            while start < stop:
                end = start
                size = 0
                while (
                    end < min(stop, start + self.max_lines) and size + sizes[end] <= self.max_bytes
                ):
                    size += sizes[end]
                    end += 1
                if end == start:
                    # A single minified line can exceed the entire byte budget.
                    part: list[str] = []
                    for char in lines[start]:
                        width = len(char.encode())
                        if size + width > self.max_bytes:
                            chunks.append(CodeChunk(file_path, "".join(part), start + 1, start + 1))
                            size = 0
                            part = []
                        part.append(char)
                        size += width
                    chunks.append(CodeChunk(file_path, "".join(part), start + 1, start + 1))
                    start += 1
                    continue
                body = "".join(lines[start:end])
                if body.strip():
                    chunks.append(CodeChunk(file_path, body, start + 1, end))
                if end == stop:
                    break
                start = end - min(self.overlap, (end - start) // 2)
        return chunks
