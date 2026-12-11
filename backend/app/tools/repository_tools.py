"""Explicitly scoped tools for future agent orchestration."""
from app.repository.index import RepositoryIndex


class RepositoryTools:
    def __init__(self, index: RepositoryIndex):
        self.index = index

    def list_files(self) -> list[str]:
        return list(self.index.files)

    def read_file(self, path: str) -> str:
        return self.index.read(path)

    def search_code(self, query: str) -> list[dict]:
        return [match.model_dump() for match in self.index.search(query)]

    def list_symbols(self, path: str) -> list[dict]:
        return [symbol.model_dump() for symbol in self.index.symbols(path)]
