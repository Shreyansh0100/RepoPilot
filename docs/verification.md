# What does “proposal ready” mean?

A proposal is ready for human inspection. The separate verification field describes the evidence. All workflow paths use the same policy before writing a lesson or clearing resumable calls.

| Value | What happened |
| --- | --- |
| unexecuted | The reviewer accepted the proposal without sandbox regression evidence. Inspect the patch and run tests before using it. |
| regression_passed | The original failed the generated test and the candidate passed. If an existing suite ran, it also passed. |
| acceptance_passed | Regression checks passed and an independent callback recorded a failing baseline and passing candidate. |
| blocked | The workflow stopped, evidence was inconsistent, or a requested independent check did not return the required result. |

In the boundary example, the candidate addresses an upper limit but leaves the lower limit broken. The generated regression passes. The separate check rejects it. No successful lesson should be learned from this run. A reviewer using the same model is a second prompt, not an independent test oracle.

The Python caller owns final_check. The callback writes result["acceptance"] with exactly the keys baseline and candidate. Missing, unexpected or failing outcomes prevent approval, even with recovery disabled. Exceptions still interrupt the run. Arbitrary repositories do not receive an automatically invented independent check. Hosted Studio does not execute repository tests. Existing saved runs are not reclassified.

## Reproduce locally

From backend with Python 3.12 and locked dependencies, leave the local embedder and reranker paths unset. These commands use no paid inference.

```bash
uv run --locked pytest -q tests/test_verification18.py
uv run --locked python -m app.validation.generalization
uv run --locked python -m app.validation.compare15 holdout
```

To exercise the ten scripted cases with actual isolation, start Docker, build the existing worker and run the evaluator from backend.

```bash
docker build -t repopilot-sandbox:6 sandbox_image
REPOPILOT_RETRIEVAL=v15 uv run --locked python -m app.validation.phase16 --inspect ..
```

## Description-only diagnostic

We selected six functions per package and wrote the questions with knowledge of the source. Labels were fixed before the comparison. These are author-selected tasks, not independently collected user issues. No ranker was tuned on these results. The [data](portfolio/description-results.json) includes source hashes, line labels, ranks and coverage. A null rank means the definition line did not appear in the first ten results. A relevant alternative function can still receive no credit.

| Route and model-free ranker | First | Top five | Top ten | MRR at ten |
| --- | ---: | ---: | ---: | ---: |
| Direct v10 | 7 | 9 | 10 | 0.4444 |
| Direct v15 | 6 | 10 | 12 | 0.4599 |
| Workspace v10 | 7 | 9 | 10 | 0.4306 |
| Workspace v15 | 5 | 10 | 12 | 0.4032 |

The denominator is 18 on each row. Both routes reuse the same questions. All targets were indexed. Direct search uses 2 MB and 1,500 chunks. Workspace ranking uses 8 MB, 6,000 chunks and a 16,000-byte evidence budget with the original question as both issue and query. This isolates selection from planner behavior. The results exclude neural reranking and live model calls. On the heartbeat question both versions missed the intended function even though it was indexed. This makes a useful debugging exercise.

The older 132-question comparison tested v14 against v15 with several types of explicit source clues. Its scores cannot be directly compared to these. Neither experiment estimates autonomous issue resolution.
