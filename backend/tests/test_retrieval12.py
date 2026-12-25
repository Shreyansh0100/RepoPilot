"""Offline tests: neural interfaces are exercised using controlled stand-ins."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.rag.hybrid import docstring
from app.rag.retriever import Retriever
from app.rag.workspace import rank
from app.repository.index import RepositoryIndex
from app.validation.compare12 import cases


class TestHybrid(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        path = Path(tmp.name)
        (path / "service.py").write_text(
            'class Client:\n    def send(self, payload):\n'
            '        """Transmit a message to a remote peer."""\n        return payload\n'
            'def read_config():\n    """Load settings from a file."""\n    return {}\n'
            'def calculate(value):\n    return value + 1\n'
        )
        (path / "other.py").write_text("def unrelated():\n    return 0\n")
        for args in [
            ["init", "-q"], ["add", "."],
            ["-c", "user.name=Test", "-c", "user.email=test@example.invalid",
             "commit", "-qm", "fixture"],
        ]:
            subprocess.run(["git", *args], cwd=path, check=True)
        cls.repo = RepositoryIndex(path)

    def test_flags(self):
        with patch.dict(os.environ, {"REPOPILOT_RETRIEVAL": "v12"}):
            self.assertEqual(Retriever(self.repo).mode, "v12")
            self.assertEqual(Retriever(self.repo, enhanced=True).mode, "v11")
            self.assertEqual(Retriever(self.repo, baseline=True).mode, "v10")
        with patch.dict(os.environ, {"REPOPILOT_RETRIEVAL": "v10"}):
            self.assertIsNone(Retriever(self.repo).hybrid)

    def test_docstring_truncated_definition(self):
        text = '    def f():\n        """Useful explanation."""\n        if (\n'
        self.assertEqual(docstring(text), "Useful explanation.")
        self.assertEqual(docstring("def f():\n    x = 'not a docstring'\n"), "")

    def test_docstring_search(self):
        idx = Retriever(self.repo, mode="v12")
        self.assertEqual(idx.search("Transmit a message to a remote peer")[0].symbol, "send")

    def test_exact_name(self):
        idx = Retriever(self.repo, mode="v12")
        self.assertEqual(idx.search("Client.send")[0].symbol, "send")
        self.assertEqual(idx.search("read_config")[0].symbol, "read_config")

    def test_empty_and_deterministic(self):
        idx = Retriever(self.repo, mode="v12")
        self.assertEqual(idx.search("zxywildunmatched"), [])
        self.assertEqual(idx.search("send message"), idx.search("send message"))

    def test_budget_and_provenance(self):
        idx = Retriever(self.repo, mode="v12")
        for budget in (1, 80, 16000):
            data = rank(idx, "Transmit a message", "remote peer", budget)
            self.assertEqual(data["retrieval"]["ranker"], "v12")
            self.assertLessEqual(
                sum(len((e["file_path"] + "\n" + e["content"]).encode())
                    for e in data["evidence"]), budget,
            )
            for e in data["evidence"]:
                self.assertIn(e["content"], self.repo.read(e["file_path"]))

    def test_model_load_failure(self):
        with patch.dict(os.environ, {"REPOPILOT_LOCAL_EMBEDDER": "/not-a-model"}):
            idx = Retriever(self.repo, mode="v12")
            self.assertEqual(idx.hybrid.status, "fallback")
            self.assertTrue(idx.search("load settings"))

    def test_neural_candidate_and_reranking(self):
        class Fake:
            status = "dense+cross"

            def __init__(self, documents, cache):
                self.target = next(i for i, text in enumerate(documents) if "def calculate" in text)

            def dense(self, query):
                return [self.target]

            def rerank(self, query, candidates):
                return [self.target, *(i for i in candidates if i != self.target)]

        with (
            patch.dict(os.environ, {"REPOPILOT_LOCAL_EMBEDDER": "/fake"}),
            patch("app.rag.local_models.LocalModels", Fake),
        ):
            idx = Retriever(self.repo, mode="v12")
            self.assertEqual(idx.search("arithmetic computation")[0].symbol, "calculate")
            self.assertEqual(idx.hybrid.dense_queries, 1)
            self.assertEqual(idx.hybrid.cross_queries, 1)

    def test_inference_failure(self):
        class Fake:
            status = "dense+cross"

            def __init__(self, documents, cache):
                pass

            def dense(self, query):
                raise RuntimeError("failure")

            def rerank(self, query, candidates):
                raise RuntimeError("failure")

        with (
            patch.dict(os.environ, {"REPOPILOT_LOCAL_RERANKER": "/fake"}),
            patch("app.rag.local_models.LocalModels", Fake),
        ):
            idx = Retriever(self.repo, mode="v12")
            self.assertTrue(idx.search("remote message"))
            self.assertEqual(idx.hybrid.status, "fallback")

    def test_evaluation_count(self):
        self.assertEqual(len(list(cases())), 110)
