# Phase 8.6 • Finding the implementation

This release keeps Phase 8.5's model configuration. The new search and evaluation paths run locally. GitHub mode needs internet for public source, and package setup may need internet. No OpenAI credentials are required.

## Merge from Phase 8.5 on macOS

Stop Studio with Ctrl+C first. Keep Docker Desktop running to include sandbox and storage integration tests. From the downloaded ZIP use this block.

```bash
(
  set -e
  stage="$(mktemp -d)"
  unzip -q "$HOME/Downloads/repopilot-phase-1-8-6.zip" -d "$stage"
  cd "$HOME/Documents/Repo_Pilot"
  python3 "$stage/merge_phase86.py" . --dry-run
  python3 "$stage/merge_phase86.py" .
  bash verify_phase86.sh --github
)
```

This is a cumulative archive. Use only merge_phase86.py for the upgrade. It compares four modified files with their Phase 8.5 hashes and checks added files for conflicts. It leaves config.py, environment files, databases, frontend and lockfile untouched. If an existing file conflicts, stop and compare edits. The backup beside your project includes previous versions and changes.txt. To undo, restore the backed-up files, then remove only additions in that list after checking for subsequent edits. Keep any later work separately. A second dry run should show zero changes.

## Reproduce the original issue

From backend run

```bash
uv run --locked python -m app.rag.cli --github https://github.com/psf/requests -k 3 get_encoding_from_headers
uv run --locked python -m app.rag.benchmark requests --strict
uv run --locked python -m app.rag.benchmark all --strict
```

The first result should contain the function definition in src/requests/utils.py. Check symbol, chunk.start_line, chunk.content and signals. A matching import alone does not pass. The mode field identifies the vector channel and ranking identifies the reranker. Scores are additive relevance weights, not probabilities. An exact definition contributes 4, a matching sequence of identifier words 2.4, an explicit owner 1.75 and an explicit file 1.25. Secondary evidence includes whole identifiers, source location, case, a package class and lexical similarity. Python definitions are discovered via AST without importing the repository. Other languages retain text and identifier search. The existing optional semantic channel still requires paid embeddings. Do not supply --semantic, --answer or --live for free checks.

For local-only checks run bash verify_phase86.sh from the project root. To benchmark a pre-existing Git checkout, use the corresponding project name and --local from backend, for example

```bash
uv run --locked python -m app.rag.benchmark requests --local "$HOME/Documents/requests" --strict
```

Only committed HEAD is read. Accepted projects are sample, requests, fastapi and flask. The remote benchmark clones once per project into temporary bare repositories. Both search modes see the same commit. The report under backend/storage/retrieval records commits, targets, top hits, per-query timings and missing targets without storing source excerpts. For a later rerun use a local checkout of the recorded revision. Network failures make the benchmark incomplete and return a nonzero exit code. Check GitHub connectivity and trusted certificates. Never disable certificate verification. A failed benchmark does not undo the merge.

## What changed

1. app/repository/index.py and priority.py keep up to 5,000 entries. Python files up to 512,000 bytes qualify. Other files keep the 256,000-byte cap. Over-limit omissions mark the snapshot partial, so Docker may decline incomplete snapshots. Production code gets first use of constrained index space. This can leave tests or docs outside a partial index.
2. app/rag/ranking.py keeps full identifiers alongside snake_case and acronym-aware CamelCase terms. It tracks definition lines and their enclosing class or function. Source and package-owner preferences break many ties. Include a class or path to resolve ambiguous names.
3. app/rag/retriever.py combines those features with TF-IDF and, only when explicitly configured, reciprocal rank fusion with a dense encoder. The default still caps retrieval at 2 MB and 1,500 chunks. It skips files that no longer fit so smaller ones can still qualify. app/rag/cli.py exposes each hit's contributions.
4. app/agents/repository_agent.py combines planner and issue hits, prioritizes requested files and definitions, deduplicates and respects the evidence budget. This also changes what Studio's investigator sees on real runs. The scripted opening demo stays scripted.
5. app/rag/benchmark.py and tests/test_retrieval86.py evaluate retrieval and exercise the agent path. verify_phase86.sh runs the existing Phase 8.5 checks before the optional public benchmark.

## Reading the evaluation

Each query has one labeled file and definition line. Recall@K counts queries where a top-K chunk covers that line. MRR@20 averages reciprocal ranks, counting a miss as zero. Missing symbols and exclusions count as misses. The baseline reproduces 8.5's lexical scoring, file limits and ordering. This measures the combined effect of indexing and ranking. Build time includes Git reads and indexing. Search timings use five warm searches per query after one initial search, excluding cloning, indexing and network time. Machine load affects results.

Strict mode checks selected exact identifier probes at rank one, requires every labeled symbol to exist and checks that aggregate MRR@20 does not decline. It does not require perfect recall on descriptive questions. A failure can indicate upstream changes. Inspect individual ranks, indexed flags and truncation before changing the labels.

### Recorded local run

See phase-8.6-results.json for archive names, SHA-256 hashes, local snapshot IDs, ranked hits and measurements. The four source distributions were obtained from PyPI, verified against published file hashes and committed to temporary local Git repos. GitHub HEAD and its extra files can produce different results.

| Measure | 8.5 | 8.6 |
|---|---:|---:|
| Recall@1 | 3/24 | 20/24 |
| Recall@3 | 6/24 | 20/24 |
| Recall@5 | 10/24 | 21/24 |
| MRR@20 | 0.254 | 0.844 |
| Median search | 1.47 ms | 2.28 ms |
| p95 search | 3.32 ms | 5.15 ms |

18 development queries informed ranking choices. Six additional plain-English queries were added after freezing the weights. Of those six, first-place matches improved from one to two, and top-five matches stayed at three. The Flask callback query fell from 20th to outside the cutoff. Both FastAPI scenario questions missed the top 20. FastAPI and Flask reached the chunk cap. This small diagnostic set cannot predict performance on arbitrary projects, model reasoning or patch quality.
