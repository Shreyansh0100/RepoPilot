# Phase 15 retrieval evaluation

The question is whether explicit evidence in a bug report can direct the agent to a more useful excerpt. The stored default remains v10. The v15 option builds on v14, including its hybrid ranking and Python graph. No external service, new dependency or migration is required.

## Try it locally

In the backend of the Phase 15 worktree, use one-command overrides. The CLI reads committed Git objects at HEAD. Neither command requests embeddings or an answer from a hosted model.

```bash
REPOPILOT_RETRIEVAL=v15 REPOPILOT_ALLOW_PAID=0 uv run --locked python -m app.rag.cli --local .. 'Investigate backend/app/repository/github.py:68' -k 3
REPOPILOT_RETRIEVAL=v15 REPOPILOT_ALLOW_PAID=0 uv run --locked python -m app.rag.cli --local .. 'Who calls github_url?' -k 3
```

Omit the override to return to the configured ranker. Before the local merge the example reads Phase 14 source with Phase 15 Python code.

## How evidence is selected

| Input | Selection rule | Failure mode |
| --- | --- | --- |
| Python traceback, path.py:42 or path.py#L42 | Prefer the last resolvable frame and a chunk containing that line, favoring central context in overlaps | Old line numbers can be wrong on a different commit. Ambiguous suffixes and out-of-range locations receive no boost. |
| Quoted exception text | Match one literal phrase on a unique non-comment source line in an indexed Python file | Interpolated messages, multiple matching lines and split strings may be missed. A match does not prove the exception was raised. |
| Documentation excerpt | Use existing hybrid token sets to shortlist candidates. Require a distinctive contiguous normalized match in a single parsed docstring | Paraphrases and very common phrases generally fall through. |
| Relationship request | Keep Phase 14 graph traversal ahead of these rules | Static resolution still misses dynamic calls. |

The resolver uses existing chunks only. It never reads a path supplied in the question or executes repository code. Direct search labels the boost in signals. Workspace placement uses the issue text, honors the byte limit and records the selected anchor in retrieval metadata. Explicit references can be stale or misleading. Treat them as navigation clues.

## Evaluation design

| Set | Inputs | Purpose |
| --- | --- | --- |
| dev | packaging, h11 | Develop the three rules |
| holdout | AnyIO, Pluggy, Tenacity, urllib3, Uvicorn | Compare locked package sources after freezing the ranker |
| public | attrs, Rich, ItsDangerous | Fresh Git trees including additional project files under the existing indexing limits |
| legacy | 110 earlier queries plus 22 relationship questions on both routes | Compare exact ordered file and line ranges |

The first two sets use installed Python package source snapshots, which exclude most repository tests and documentation. The full repository set uses the first successful shallow bare clone of each public repository. Its commit is recorded under storage/validation/phase15-snapshots. Keep this directory for reruns. A new machine may fetch different revisions. No remote code is executed. Avoid comparing runs with different fingerprints as if they shared a corpus.

For each project, the labeler samples up to six unique examples per automated category in stable hash order before retrieval. Tracebacks use source locations from return, assert and raise statements. Diagnostics use literal exception messages. Documentation queries reuse text from docstrings. Identifiers use exact names. These are source-derived probes. They do not establish how well the model understands a user's intent. The holdout also includes 20 separately authored paraphrases with unique path and definition labels. They are internal judgments and may omit other acceptable answers. The evaluator passes only the question into search.

The source-label window covers up to 8 MB of prioritized Python files. Indexing uses 2 MB and 1,500 chunks for direct search, 8 MB and 6,000 chunks for workspace selection. Workspace ranking uses a 16,000-byte budget with the same question as issue and plan, without a live planner. Targets outside the index count as misses. The evaluation disables neural models and paid providers.

## Reproduce the comparison

From backend, with local embedder and reranker variables unset, the four commands are also run by the bundle's full test script.

```bash
uv run --locked python -m app.validation.compare15 dev
uv run --locked python -m app.validation.compare15 holdout
uv run --locked python -m app.validation.compare15 public
uv run --locked python -m app.validation.compare15 legacy --snapshot-root "$HOME/Documents/Repo_Pilot-phase12/backend/storage/validation/phase12-snapshots"
```

Read storage/validation/phase15-*.json. Each paired report records the ranker fingerprint, source version or revision, question fingerprint, ranked ranges, targets, build time, median and p95 query times, peak process memory and unindexed counts. Hit@k is a count of queries whose target line falls in the first k chunks. MRR@10 averages reciprocal ranks, using zero for misses. Query timings exclude indexing. v14 runs first, so do not interpret small latency differences as speedups. The two routes reuse questions and must be reported separately.

Each new split requires at least ten questions per project, all automated categories across the split, no measured rank loss on either route, unchanged ordered evidence for controls and at least one additional first-place traceback result on each route. The compatibility check independently compares 110 previous lists and 44 graph lists. A failing gate blocks the local merge. Preserve the failure and diagnose label drift, missing indexes and genuine ranking regressions separately. Once results inform changes, retire the affected split from blind evaluation and choose fresh projects.

## Production decision

Keep v15 opt-in. Before enabling it on a hosted system, measure cold index builds, peak resident memory and end-to-end latency on a staging instance with the same resource limits. Verify authentication, session expiry, cancellation, provider outages, database failure, cache degradation and restart recovery. Exercise a backup restore and an image rollback. Check actual multi-file bug reports with independently reviewed patches and tests. Scripted replay cannot establish live provider quality. Run CI and a smoke test of the exact release candidate before rollout. Keep the current image, configuration and backups available.
