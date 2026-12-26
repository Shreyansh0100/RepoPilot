# Local hybrid code search

The default stays v10. Set REPOPILOT_RETRIEVAL=v19 for one command to use v18 plus GrepAI. Use v18 to compare native results. There is no automatic indexing at request time or hosted service rollout.

## Why this exists

The previous FastAPI test missed the definition of solve_dependencies within ten direct results for three rankers. v18 found a similarly named helper. Truncation alone does not prove that the target was absent. The older lexical index depends heavily on token overlap. A separate embedding index may find code outside the native 1,500-chunk window. MCP is the transport, so gains depend on the index and the query.

## Local setup on macOS

Install [GrepAI](https://yoanbernabeu.github.io/grepai/installation/) and Ollama. Use a GrepAI build with init, index and mcp-serve. Start Ollama locally, download nomic-embed-text and run these commands from backend. Replace the repository path with a trusted checkout. The project uses the Python dependencies in uv.lock.

```bash
export REPOPILOT_ALLOW_PAID=0
unset REPOPILOT_LOCAL_EMBEDDER REPOPILOT_LOCAL_RERANKER
repo=/absolute/path/to/fastapi
uv run --locked python -m app.rag.grepai_index "$repo"
REPOPILOT_RETRIEVAL=v19 uv run --locked python -m app.rag.cli --local "$repo" "Where are dependencies resolved before executing an endpoint?" -k 10
uv run --locked python -u -m app.validation.compare19 "$repo"
```

The indexer invokes grepai init with Ollama and GOB, checks the local provider configuration and runs grepai index once. Do not run these commands for code you lack permission to copy. The cache under ~/.cache/repopilot/grepai-v1/<full-commit> contains actual local source and index data. Protect it like the source itself. To rebuild after a model or binary change move that one commit directory outside the cache, then repeat indexing. There is no automatic garbage collection. Use a trusted local installation, PATH, home directory and Ollama service. The subprocess environment excludes inherited API keys. This is not an OS sandbox.

## Search and reliability

- A fresh private directory holds regular committed source blobs only, up to 16 million bytes after metadata and per-file limits. Dot paths, tests recognized by repository priority, docs, symlinks and repository GrepAI config are excluded. No code is imported. GrepAI can further filter files. The exported count describes inputs, not guaranteed indexed coverage.
- The MCP client starts grepai mcp-serve on demand over stdio, negotiates the protocol, lists tools and calls only grepai_search. A two-million-byte output cap and 18-second protocol deadline bound each invocation. A workflow can issue multiple searches. Starting a process per call adds latency.
- Tool output is a location hint. Each candidate needs a valid line interval in the exported manifest and matching Git blob ID. RepoPilot re-reads committed text, selects an overlapping native chunk and deduplicates. The returned text from the MCP server is ignored.
- Phase 19.1 bounds semantic promotion. A shared location can move up one native place. An unmatched semantic candidate starts with priority 6.5 or later and can fill shorter result sets. This is conservative and can still demote lower-ranked native hits. With six or more native results it limits discovery at the very top. Later graph, anchor, agent and context rules can change the order.
- For an eligible before/after question with usable MCP evidence, a Python graph pass looks for two resolved calls within one scope, using up to 24 files and 3 MB. A unique matching callee can take first place. Relative line order is a hint, not proof of runtime order across branches. This pass also uses native code. Do not attribute its wins to embeddings alone.
- The comparison reports the target rank in mapped semantic chunks before mixing, as well as the selected order hint. The original eight questions informed the adjustments, so this is regression testing. Confirm on new repositories before changing defaults.
- Short or explicit code references and recognized graph intents stay native. The existing relationship graph continues to handle callers. GrepAI call tracing is not enabled. The local index must be prepared for each commit. Prepared snapshots can also serve the local agent on the same commit. The default hosted image has no local MCP dependencies installed.
- In direct JSON or workspace retrieval telemetry inspect grepai.status. used means verified candidates entered fusion, not necessarily that the right function was returned. native_explicit indicates bypass. fallback indicates an unavailable server, missing cache, incompatible protocol, invalid config or another failure. no_verified_hits means zero usable locations. The existing route field describes the native stage.

## Measuring behavior

The supplied eight FastAPI questions are a regression diagnostic. They include the original failure and are not independent evaluation. The comparison uses direct search and workspace gather with identical issue and planner text. Both require a returned chunk containing the labeled definition line. It prints ranks, hits at 1/5/10, MRR@10 and median time including per-query native indexing but excluding initial embedding index preparation. v18 runs first. Timings include cache effects. A missing MCP response or any reduction in per-route top-five or top-ten counts fails the command. A tie does not prove a gain. Review individual regressions and latency before enabling v19. The comparison does not measure patch correctness.

For another checkout, index it first. Supply --labels /path/questions.json --out storage/validation/new-run.json to app.validation.compare19. Follow app/validation/fastapi19.json with one natural-language question, path, and unique Python function or class per row. Use prose without explicit code identifiers for this MCP gate. Freeze unseen questions and revisions before comparing. Report unsuccessful runs too.

See [MCP tools](https://yoanbernabeu.github.io/grepai/mcp/) and [indexing](https://yoanbernabeu.github.io/grepai/commands/grepai_index/). New GrepAI schema versions may require adapter changes. Use the test harness after upgrades.
