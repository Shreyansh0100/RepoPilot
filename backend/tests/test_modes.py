from app.rag import modes


def test_retrieval_profiles(monkeypatch):
    monkeypatch.delenv("REPOPILOT_RETRIEVAL", raising=False)
    assert modes.configured() == "v10"
    layers = (modes.FIELDS, modes.HYBRID, modes.RELATIONS, modes.ANCHORS, modes.PROSE, modes.MCP)
    for depth, version in enumerate(("v10", "v11", "v12", "v14", "v15", "v18", "v19")):
        monkeypatch.setenv("REPOPILOT_RETRIEVAL", version)
        assert modes.uses_prose() == (depth >= 5)
        assert [version in layer for layer in layers] == [i < depth for i in range(6)]
