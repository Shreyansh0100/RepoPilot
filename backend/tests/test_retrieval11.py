"""Run via unittest or pytest, without network, models or Docker."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.rag.retriever import Retriever
from app.rag.workspace import rank
from app.repository.index import RepositoryIndex
from app.validation.compare11 import tasks


class TestRanking(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        p = Path(tmp.name)
        (p / "service.py").write_text(
            "class Vault:\n    def get_config_params(self): return {}\n"
            "    def status(self): return True\n"
            "def archive_message(msg): return msg\n"
        )
        (p / "other.py").write_text(
            "class Other:\n    def status(self): return False\n"
            "from service import archive_message\n"
        )
        (p / "test_box.py").write_text("def archive_message(msg): return msg\n")
        (p / "broken.py").write_text("def broken(\n")
        for args in [["init", "-q"], ["add", "."],
                     ["-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                      "commit", "-qm", "fixture"]]:
            subprocess.run(["git", *args], cwd=p, check=True)
        cls.repo = RepositoryIndex(p)
        cls.idx = Retriever(cls.repo, enhanced=True)

    def test_flag(self):
        with patch.dict(os.environ, REPOPILOT_RETRIEVAL="v10"):
            self.assertIsNone(Retriever(self.repo).fields)
        with patch.dict(os.environ, REPOPILOT_RETRIEVAL="v11"):
            self.assertIsNotNone(Retriever(self.repo).fields)
            self.assertIsNone(Retriever(self.repo, baseline=True).fields)

    def test_abbreviations(self):
        hit = self.idx.search("configuration parameters")[0]
        self.assertEqual(hit.symbol, "get_config_params")
        self.assertGreater(hit.signals["field_bm25"], 0)

    def test_exact(self):
        self.assertEqual(self.idx.search("archive_message")[0].chunk.file_path, "service.py")
        self.assertEqual(self.idx.search("Other.status")[0].chunk.file_path, "other.py")
        self.assertEqual(self.idx.search("Vault.status")[0].chunk.file_path, "service.py")

    def test_path(self):
        hit = self.idx.search("archive_message test_box.py")[0]
        self.assertEqual(hit.chunk.file_path, "test_box.py")

    def test_missing(self):
        self.assertFalse(self.idx.search("unmatchedXYZ999"))

    def test_duplicate(self):
        with patch.object(self.idx, "search", wraps=self.idx.search) as spy:
            data = rank(self.idx, "archive_message", "archive_message", 2000)
            self.assertEqual(spy.call_count, 1)
            self.assertEqual(data["retrieval"]["ranker"], "v11")

    def test_budget_and_provenance(self):
        for budget in [1, 60, 200, 16000]:
            data = rank(self.idx, "archive message", "status", budget)["evidence"]
            self.assertLessEqual(sum(len((e["file_path"] + "\n" + e["content"]).encode())
                                     for e in data), budget)
            self.assertEqual(len({(e["file_path"], e["start_line"]) for e in data}), len(data))
            for i, e in enumerate(data, 1):
                self.assertEqual(e["id"], i)
                self.assertIn(e["content"], self.repo.read(e["file_path"]))

    def test_dense(self):
        class Fake:
            model = "fixture"
            requests = 0

            def embed(self, texts):
                self.requests += 1
                return [[1, 0] for _ in texts]

        fake = Fake()
        result = rank(self.idx, "Vault.status", "status", 2000, fake)
        self.assertEqual(result["retrieval"]["mode"], "hybrid")
        self.assertEqual(fake.requests, 1)

    def test_labels(self):
        self.assertEqual(len(list(tasks())), 86)

    def test_deterministic(self):
        self.assertEqual(self.idx.search("status"), self.idx.search("status"))
