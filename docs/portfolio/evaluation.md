# RepoPilot | Evaluation card

## Scope and provenance

Local post-cleanup release verification completed on 25 December 2026 using `bash verify.sh --full`. The verified cleanup was subsequently committed as `774c9ac` on `main`. The figures below are transcribed from the operator's actual verification output, not a claim about the latest GitHub Actions run, production load or live model quality.

**Release integration:** 185 automated tests passed with zero skips and one dependency deprecation warning. The TypeScript check and production build, Ruff, PostgreSQL/Redis readiness and migrations, Docker sandbox, read-only history API smoke test, public retrieval, scripted replay and hosted Compose configuration validation completed. The Compose configuration test used dummy credentials; it did not authenticate against the live deployment.

## Retrieval benchmark A — 24 queries

Four public Git snapshots were used for both baseline and improved ranking during this run:

| Repository | Commit prefix |
| --- | --- |
| PyPA sampleproject | `621e4974ca25` |
| Requests | `76dfda3dbbe3` |
| FastAPI | `a2041abbd9a8` |
| Flask | `49943b5a9441` |

| Metric | Baseline | Improved |
| --- | ---: | ---: |
| Recall@1 | 0.0833 (2/24) | 0.8333 (20/24) |
| Recall@3 | 0.3333 (8/24) | 0.8333 (20/24) |
| Recall@5 | 0.4167 (10/24) | 0.8750 (21/24) |
| MRR@20 | 0.2374 | 0.8417 |
| Median retrieval time | 1.374 ms | 2.248 ms |
| p95 retrieval time | 2.433 ms | 3.536 ms |

Latency is measured by the local benchmark, not end-to-end Studio latency or a production service-level objective.

- **Development queries (18):** Recall@1 increased from 1/18 to 18/18. These queries informed ranking development.
- **Descriptive queries (6):** Recall@1 increased from 1/6 to 2/6. Natural-language retrieval remains a significant limitation.

A hit means that a ranked source chunk covers the annotated definition line. Recall@k is the fraction of queries with a target in the first k results. MRR@20 averages the reciprocal rank of the first target within the first 20 results (zero otherwise).

The earlier [archived experiment](../history/phase-8.6-results.json) used local source-distribution snapshots and recorded a different baseline (3/24). Do not combine its baseline with this live-Git snapshot experiment.

## Retrieval diagnostic B — 50 probes

Additional public-code questions from Requests, Flask and FastAPI:

| Metric | Hits | Score |
| --- | ---: | ---: |
| Recall@1 | 22/50 | 44% |
| Recall@3 | 25/50 | 50% |
| Recall@5 | 29/50 | 58% |
| Recall@10 | 33/50 | 66% |

This diagnostic set has informed ranking development. The source module is named `holdout.py`, but that does not make the current results an untouched independent holdout. A meaningful next evaluation should reserve fresh repository/task queries before tuning and publish a protocol, commit IDs and error categories.

## Scripted end-to-end repair

Source: `pypa/sampleproject`, commit `621e4974ca25ce531773def586ba3ed8e736b3fc`, restricted to three reviewed blobs.

| Check | Observed outcome |
| --- | --- |
| Trace | planner → repository → investigator → solution → testing → reviewer |
| Original regression | failed |
| Candidate regression | passed |
| Existing repository test | passed |
| Independent acceptance | original failed; candidate passed |
| Live model calls | 0 |

This exercises the actual graph and Docker validation with scripted provider responses and an independent contract. It shows that the validation path works, not that real models solve arbitrary issues.

## Reproduce

From the repository root, with Docker Desktop running and prerequisites installed:

```bash
bash verify.sh --full
```

For focused checks, after local setup:

```bash
cd backend
uv run --locked python -m app.rag.benchmark all --strict
uv run --locked python -m app.validation.holdout
uv run --locked python -m app.validation.replay
```

Reports are generated privately under `backend/storage/retrieval/` and `backend/storage/validation/`. Upstream commits, local timing and reported scores can change. Inspect reports for sensitive data before publishing anything. Use the archived reproducibility notes and the current report's pinned commits when comparing repeated runs.

## What remains unmeasured

Live-model autonomous issue-resolution rate; cost per accepted change; generalization to unseen natural-language issues; throughput and operational resilience under multi-tenant load. Integration tests and mock-provider checks must not be presented as a live-model success rate.
