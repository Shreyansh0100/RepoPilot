# Exploring code relationships in RepoPilot

Set REPOPILOT_RETRIEVAL=v14 for a single invocation to use the Python graph. The default stays v10, with v11 and v12 still available. Phase 13 added operational controls without defining a new ranker.

From the backend directory, try these after installation. Git reads the committed snapshot at HEAD, so before the merge the corpus itself still reflects Phase 13.

```bash
REPOPILOT_RETRIEVAL=v14 uv run --locked python -m app.rag.cli --local .. "Who calls github_url?" -k 5
REPOPILOT_RETRIEVAL=v14 uv run --locked python -m app.rag.cli --local .. "tests:github_url" -k 5
```

## Reading the result

For example, a definition search for github_url should find the URL validator. Asking who calls it should lead to the clone function or a validation site. Inspect graph.paths for the qualified names, edge kinds, files and exact lines. Results after graph matches are ordinary hybrid candidates. A graph_1hop or graph_2hop score signal marks promoted direct hits. The path list describes candidates before the final k and byte limits. Use the returned excerpts as citations.

| Query | What the graph follows |
| --- | --- |
| callers:github_url | Reverse calls to the actual call site |
| callees:app.repository.github.clone | Forward calls to definition chunks |
| imports:app.rag.workspace | Imports made at module scope |
| importers:app.rag.embeddings | Import sites in modules and local scopes |
| subclasses:RepoPilotError | Direct derived classes |
| bases:LiveError | Direct bases |
| tests:github_url | One or two reverse calls into test files |
| impact:app.agents.testing_agent.prepare | Up to two reverse call, import or inheritance steps |

Natural phrasing includes “Who calls X?”, “What does X call?”, “Which tests cover X?” and “Where is X called?”. Use exact identifier case. Qualify ambiguous names with the module and class. Test links show static references. They do not establish executed test coverage.

## Implementation

1. Retriever retains indexed Python source in v14 only. On the first relationship question, Relations builds a graph in memory from those same blobs, discards its extra source references and reuses the graph for that Retriever. Each new Studio index pays its own first-query cost.
2. Collector records Python definitions, nested scopes, aliases, relative imports, calls and base classes. A second pass resolves references after seeing the indexed definitions. The index never imports or executes repository files.
3. Resolve the anchor by full name or unique dotted suffix. A bounded breadth-first walk checks the requested direction, avoids cycles, prioritizes shorter routes and production paths, then uses Phase 12 rank to break ties. The graph promotes up to eight distinct chunks. Scores are ordering signals, not calibrated probabilities.
4. Studio starts with three linked candidates and adds supporting call sites and definitions before filling remaining space. Existing document-byte checks, deduplication, ten-excerpt workspace limit and six-excerpt direct agent limit remain in place. A relationship path can be incomplete under a tight budget.
5. Missing, ambiguous and unresolved anchors use the existing ranking. Ordinary questions bypass graph construction. Paths, status and graph counts are exposed through CLI JSON and workspace retrieval metadata.

## Limits

- Python and Python stubs only. The source layout supports root packages, src and backend. Dynamic dispatch, arbitrary object types, star imports, decorators, lambdas, generated code and conditional bindings may be missed or misidentified. Simple self and cls calls and up to three re-export steps are supported.
- Index limits still apply. The graph additionally caps AST traversal at 350,000 nodes across files, definitions and modules at 16,000, pending references at 48,000 and edge visits per query at 256. The parser must first parse an individual file. These bounds are not a hard memory guarantee.
- Check truncated, partial_index, graph.partial and graph.status. A limited result is incomplete. Missing edges are not proof that no caller exists.
- The implementation is process-local. No graph server, database migration, external model or new dependency is required. Use the existing deployment mode until staging has measured latency and peak memory.

## Evaluation

From backend, run `uv run --locked python -m app.validation.compare14` with local model paths unset. Tests use the committed backend and installed HTTPX, Starlette and python-dotenv sources. The full bundle runner also passes --snapshot-root to compare the same ordered file and line ranges on the 110 Phase 12 questions.

The 22 hand-labeled development questions include multiple valid excerpts for some queries. Hit@k counts questions with any labeled line in the first k chunks. Lines@10 counts covered labeled lines, including distinct sites in one file. Labels are selected positives, not exhaustive relevance judgments. The comparison checks for an aggregate top-one increase and no drop in top-five hits or top-ten labeled lines on either path. Inspect individual misses and timings in storage/validation/phase14-*.json before drawing conclusions. A new blind evaluation and deployment resource measurements are still needed.
