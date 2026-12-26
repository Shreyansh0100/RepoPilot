# Searching by behavior

Use v18 when you have a description and can inspect several candidates. The shipped default remains v10. Search reads committed files at a pinned revision. Commands below run from backend and need no provider keys.

```bash
unset REPOPILOT_LOCAL_EMBEDDER REPOPILOT_LOCAL_RERANKER
export REPOPILOT_ALLOW_PAID=0
REPOPILOT_RETRIEVAL=v18 uv run --locked python -m app.rag.cli --local .. "Which code rejects invalid repository URLs before cloning?" -k 5
uv run --locked python -m app.validation.prose > /tmp/repopilot-prose.json
uv run --locked python -m app.validation.fieldtest .. ../docs/portfolio/repofield.json --workspace
```

## What changes

1. For ordinary descriptions of four or more words, v18 looks for overlapping terms and related programming vocabulary in names, docstrings and code. At least one literal term and two distinct matches are required for the extra score. It discounts expanded words, common terms and long bodies. A result can enter from the inverted index even if outside the original shortlist. The first two original candidates are protected within the first five during this step.
2. Explicit identifiers, links to code and recognized relationship queries bypass prose reranking. Neural scoring is separate. No training, remote embeddings or provider calls were used for these results. The dictionary can conflate concepts such as checking and rejecting. Completely different wording can still miss.
3. For eligible prose on trees of at least 1.8 MB, the CLI and workflow also prioritize Python files using paths, definition names and short excerpts. This scans up to 16 MB of eligible blobs before filling the ordinary index. It trades cold-start time for coverage. A prebuilt Retriever alone cannot reorder files after indexing.

## Definition-line hits

A hit requires a returned chunk containing the labeled definition line in the correct file. Counts below are cumulative at ranks 1, 5 and 10. Workspace exercises the ranking function with identical issue and query text and a 16,000-character evidence budget. It excludes planner behavior, additional repository navigation and live model quality.

| Split | Route | v10 | v15 | v18 |
|---|---|---|---|---|
| Prior 38 | Direct | 15 / 21 / 24 | 15 / 23 / 30 | 18 / 27 / 33 |
| New 18 | Direct | 4 / 10 / 10 | 8 / 12 / 15 | 7 / 14 / 15 |
| All 56 | Direct | 19 / 31 / 34 | 23 / 35 / 45 | 25 / 41 / 48 |
| Prior 38 | Workspace | 13 / 20 / 23 | 11 / 24 / 30 | 17 / 25 / 31 |
| New 18 | Workspace | 6 / 10 / 11 | 7 / 11 / 15 | 7 / 12 / 15 |
| All 56 | Workspace | 19 / 30 / 34 | 18 / 35 / 45 | 24 / 37 / 46 |

[Questions, targets, source fingerprints and ranks](portfolio/prose-results.json). The 38 earlier cases informed development. The 18 additional questions cover httpcore, structlog and pydantic_settings and were written with source knowledge before scoring. This is a small internal transfer check. Both routes reuse the same 56 questions. These package comparisons use fixed indexes to isolate scoring. Treat all released cases as regression data from now on.

## Where it struggles

- [RepoPilot itself](portfolio/self-run.json), reconstructed Git tree of release c485481, 199 files. With an 8 MB / 6,000 chunk workspace index all eight targets were present. v15 and v18 each found just three within five and one first. The bottleneck here is ranking or ambiguous labels.
- [Python 3.12 standard library subset](portfolio/stdlib-run.json), local 601-file Git fixture, ten questions. At 2 MB / 1,500 chunks, static direct indexing missed every target before ranking. Query-specific v18 included eight, returned two within five and four within ten. Ten cold selections and searches took about 25 seconds on the review host. This diagnostic motivated file selection, so it cannot establish generalization. Fixture commit IDs in these two reports are local, unrelated to upstream history. The standard library snapshot is excluded from this distribution.

## Test an unfamiliar repository

Choose a committed Python checkout. Freeze the revision and write 20–30 questions about observable behavior before reviewing rankings. Include cross-file behavior, error handling and configuration. Have a second person identify acceptable locations. The current harness scores one definition per question, so inspect other valid answers manually. Use [this JSON example](portfolio/repofield.json). Each entry contains a question, repository-relative file and unique function or class name. Prefix a top-level name with :: to disambiguate. Missing or ambiguous definitions stop evaluation.

```bash
uv run --locked python -m app.validation.fieldtest /path/to/checkout /path/to/labels.json > /tmp/direct.json
uv run --locked python -m app.validation.fieldtest /path/to/checkout /path/to/labels.json --workspace > /tmp/workspace.json
```

Compare unindexed counts first, then inspect rank and first result for every miss. v18_focused rebuilds per query and can take minutes. Its total time includes queries, while static build time excludes queries. Workspace here uses the larger index and rank function, without the full gather or planning stage. Never mix these timings. For repair claims, separately use historical issues at their pre-fix commits, keep reference patches and acceptance tests hidden, and record all failures, test outcomes, cost and time. A retrieved line alone proves no repair.
