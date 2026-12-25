# RepoPilot • Five-minute demonstration

1. Open Studio and explain that the default model replies are scripted. Show the real, pinned Git snapshot and six agent roles.
2. Choose New run → Demo. Enable Docker tests, history and two repairs. Open the testing agent and explain why the first comparison fails the boundary test. Compare the repaired diff, candidate result and reviewer verdict.
3. Open Settings → Session activity → Latest trace. Identify the repeated agent and its timing. Run the demo again and check history and recalled paths. Explain that PostgreSQL owns durable records while Redis caches versioned event lists.
4. In backend run uv run --locked python -m app.rag.benchmark requests --strict. Locate get_encoding_from_headers and explain the difference between an import and an AST definition. Mention truncation, query selection and the difference between descriptive and identifier queries.
5. Run uv run --locked python -m app.validation.replay after reviewing the three PyPA blobs. Explain that the proposal is scripted. Docker runs an upstream test and a separate contract covering default, positive, negative and zero steps plus the keyword-only requirement.

## Questions to prepare

**Why use a graph?** The supervisor chooses the next node from workflow state. A test or reviewer can return a bounded correction request. A terminal state preserves the reason for failure.

**How do you prevent fabricated changes?** Check citations, exact original substrings, overlapping edits and Python syntax before constructing a candidate. A syntactically valid patch can still be incorrect.

**Why test the original tree?** If the regression already passes there, it does not demonstrate the proposed repair. Independent assertions reduce the risk of an overly permissive generated test.

**What remains unproven?** Live model accuracy, cost per successful autonomous fix, broad natural-language retrieval quality and operational safety under hostile multi-tenant loads. Report only measurements you can reproduce.

**Where should I start reading?** Follow app/studio/server.py → app/studio/runtime.py → app/graph/workflow.py → app/agents/supervisor.py. Trace one repair through the testing agent, then compare it with app/validation/replay.py and tests/test_phase9.py.
