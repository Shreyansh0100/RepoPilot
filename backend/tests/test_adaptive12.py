from types import SimpleNamespace

from app.rag.hybrid import HybridIndex, protect


def test_reservations():
    original = list(range(20))
    ranked = list(reversed(original))
    output = protect(ranked, original, 3, 5)
    assert output[:5] == [19, 18, 2, 1, 0]
    assert sorted(output) == original
    assert protect([], [], 3, 5) == []


def test_confidence_bypasses_models():
    idx = HybridIndex([], {})
    old = [SimpleNamespace(score=s, signals={}) for s in [5, 1]]
    assert idx.rank("specific question", old) == old
    assert idx.route == "lexical"


def test_direct_preserves_leader_and_recall():
    old = list(range(40))
    ranked = protect(list(reversed(old)), old, 3, 5)
    ranked = protect(ranked, old, 8, 10)
    ranked = protect(ranked, old, 1, 1)
    assert ranked[0] == 0
    assert set(old[:8]) <= set(ranked[:10])
    assert sorted(ranked) == old


def test_offline_direct_preserves_order_and_scores(monkeypatch):
    monkeypatch.delenv("REPOPILOT_LOCAL_EMBEDDER", raising=False)
    monkeypatch.delenv("REPOPILOT_LOCAL_RERANKER", raising=False)
    idx = HybridIndex([], {})
    old = [SimpleNamespace(score=1 / i, signals={}) for i in range(10, 26)]
    assert idx.rank("ordinary natural language search", old) is old
    assert idx.route == "lexical"
