# Investigating Python repositories

The default retrieval path remains available. Local Studio offers an experimental investigator for public GitHub repositories when using Gemini. Hosted Studio rejects this mode. Use only public, non-sensitive material. File names, issues, tool summaries and source excerpts can be sent to Google.

## Why try a loop?

The single-pass investigator received a fixed evidence set. In the developer's 18-question transfer run on packaging, redis-py and Pydantic, both v18 and v19 found the target in the first five results on 4/18 questions and in the first ten on 7/18, on both routes. The FastAPI development case reached 7/8 at five with v19. Those are different sets. Neither measures the new workflow. The identified problem is weak coverage of relevant answers. The reports alone cannot distinguish missing source, ranking errors, label ambiguity and misunderstood queries.

## How it works

1. The existing planner and repository stage pin a commit and identify eligible Python files. The opt-in path skips the old fused ranking step.
2. A nested LangGraph sends a fresh structured request each round with the issue, plan query, sample paths, prior observations and accumulated source. Gemini selects one function via native function calling. Automatic tool execution is disabled. The application validates the action and owns the loop.
3. Multiword search uses a bounded Python definition index and can interleave verified matches from a prepared GrepAI snapshot with local Ollama embeddings. See [evaluation details](evaluation-21.md). Trace tools try local MCP first. Unavailable or unusable responses fall back to lexical overlap or static Python relationships. Exact text, file names, definitions, imports and range reads work directly against Git. No shell tool, automatic cloning by the model or permission to write to the repository.
4. Local MCP intervals must match a tracked path, blob identity in the manifest and valid lines. Content comes from Git. The loop retains bounded excerpts and avoids repeated requests. A model can inspect a second explanation or abstain. A finish decision requires at least one visible evidence ID and a matching quote for every citation. This validates provenance. A correct diagnosis still needs review.
5. The normal solution, testing, reviewer and verification stages receive cited excerpts first. Edits must use cited IDs and match the original source. Review the patch manually. An unexecuted proposal has no sandbox result. Independent acceptance is limited to supported cases.

## Citation checks

Gemini selects up to six distinct evidence IDs with inclusive absolute line ranges. Python extracts the original lines from the pinned excerpts, including indentation and line endings. Each range must stay inside its own excerpt. The combined quotes are bounded by the 12,000-byte evidence budget. Short selections are preferred. Longer selections are retained exactly, without expanding them to include an expected answer. Repeated reads retain only previously unseen lines. The model sees numbered lines, while stored source stays unchanged.

The investigator can finish immediately. With evidence available it asks for a final answer after two consecutive unproductive tools, near the context limit, or when two decisions remain. A rejected selection receives one correction opportunity within the six-decision ceiling when time and budget permit. Further failure requires review. Inspect citation_failures, final_reason, spans and quotes. A provider outage can still interrupt any step. A matching line establishes provenance, not semantic accuracy.

## Reproduce

From backend, run `uv sync --locked` then `uv run --locked python -m app.validation.phase20`. The scripted session fixture starts with an unsuccessful lookup and follows up with a read. Its reviewer rejects an incorrect first edit. No model requests. Add `--docker` with the existing sandbox image for a regression run.

From frontend run `npm ci` and `npm run build`. From the repository root run `bash start_gemini.sh --only studio` only after checking the project is on the free tier with billing disabled. Use the interactive prompt. Choose public GitHub, Gemini and **Investigate Python code**. Resume and Gemini embedding reranking are incompatible. Docker access for live Gemini remains restricted to the reviewed sample. For general repositories leave Docker and persistence off. No key is required for the scripted test.

For local semantic tools prepare the exact public checkout from backend with `uv run --locked python -m app.rag.grepai_index /absolute/path/to/checkout` using GrepAI and loopback Ollama with nomic-embed-text. This stores a local copy under ~/.cache/repopilot/grepai-v1. Studio clones the current public HEAD. A changed SHA needs its own index. The workflow works without a prepared cache using fallback tools.

## Boundaries and evaluation

- Six decisions including the terminal call, at most ten metered requests per workflow, with three reserved while investigating for initial solution, test and review. Retries consume capacity. The next call is blocked once reported usage reaches 24,000 tokens or the lower configured threshold. Missing usage blocks the next call. A single request can exceed the threshold. This is not a billing cap.
- The investigation waits up to 210 seconds overall and 25 seconds per tool. A timed-out worker thread can finish its bounded operation afterward. Studio also has its own deadline. No fallback to a paid model. The application cannot check Google billing.
- Git metadata limits apply. The local scan covers up to 5 MB of eligible Python source, with up to 6,000 Python definitions and 3,000 chunks for graph and lexical fallback. Reads can reach other eligible paths in the snapshot. Up to twelve excerpts and at most 12,000 source bytes, subject to the workflow budget. Static traces may miss dynamic dispatch. A missing result cannot establish absence.
- For a quality comparison freeze new questions, acceptable locations and Git SHAs before tuning. Compare target presence in cited evidence, unsupported diagnoses, abstention, runtime and usage per issue. Keep failed and timed-out cases in the denominator. Check proposal correctness separately with independent tests. The supplied FastAPI check is a development example.
