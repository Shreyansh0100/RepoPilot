# Phase 16 agent recovery and evaluation

Use the opt-in Python argument `run_workflow(..., recovery=True)` or the graph CLI flag `--recovery`. Hosted Studio and existing invocations keep their previous policy. This phase does not introduce a v16 retrieval mode. The evaluation runs with v15 retrieval. It never installs a patch into the repository under evaluation.

## Quick examples

From backend, try a deterministic demo and then a sandboxed demo with Docker Desktop running and the local repopilot-sandbox:6 image available.

```bash
uv run --locked python -m app.graph.cli --demo --recovery
uv run --locked python -m app.graph.cli --demo --sandbox --recovery
uv run --locked python -u -m app.validation.phase16 --inspect ..
```

The last command uses temporary Git repositories and the Docker runner. The optional inspection reads only the specified committed snapshot. It never sends that snapshot to the fixture runner. The output report is stored under backend/storage/validation/phase16-*.json. The bundle runner disables paid calls, remote tracing and local neural models.

## Recovery decisions

| Signal | Action |
| --- | --- |
| Empty evidence, known exact Python path named in the issue missing from evidence, or truncated repository metadata with sandbox execution | Stop before proposing edits and request a scope review |
| Invalid source match, edit policy or syntax | Return to the solution agent |
| Regression passes on the original, has invalid syntax or cannot run on the baseline | Ask the testing agent for another test on the same patch |
| Candidate or existing suite fails | Request a new implementation. Preserve the test that failed on the original and rerun it |
| Reviewer rejects | Return to the solution agent if the shared budget permits |
| Same source IDs and replacements submitted again in any order | Stop for human review before another test run |
| Timeout, resource failure, unavailable sandbox or provider error | Preserve failure and stop agent repairs |
| Final acceptance callback supplied but failed or missing the expected result | Block the proposal before successful memory storage |

The supervisor uses structured outcomes for these decisions. The previous regression is available for correction on a test retry. Candidate and suite failure messages are summarized before the next prompt. Model outputs, source and test text remain untrusted. Budget is shared across test and implementation retries. The default two repairs allow two additional routing decisions. Proposal attempts and repairs can therefore differ. Existing provider-level retry and consent rules remain in effect.

## Reading the report

- The assessment records the ordered agents, attempt numbers, reasons, repair routes, timings, evidence counts, final verdict and a usage summary. It does not contain hidden model reasoning. The surrounding workflow result may still include source, tests and prompts from the existing workflow. Keep it private.
- An unexecuted proposal may have been reviewed statically. Regression passed means the original failed and the proposed change passed the regression plus any available project suite. Acceptance passed additionally requires a separately supplied final check. Blocked includes insufficient evidence, failed execution and human review.
- Supply an asynchronous final_check(result) to run developer-owned acceptance tests against the original and changed snapshots. Record the exact dictionary {"baseline": "failed", "candidate": "passed"} in result["acceptance"] only if both observations hold. Never accept that result from the model. No independent acceptance test is invented for arbitrary projects.
- If a provider exposes a meter, the assessment copies reported request, token, missing-usage and estimated cost fields. Unknown figures remain null. The scripted evaluator has zero provider calls. Its structured script counts measure workflow steps, not billed requests.
- Inspection compares the 2 MB / 1,500 chunk and 8 MB / 6,000 chunk budgets with the same ordering. The expanded pass approximates capacity. Actual workspace ordering depends on the issue. Blank files, skipped binary or undecodable files, truncation and absent Python chunks are different indicators. A Python file with zero chunks may simply be empty. Explicit-path checks cover exact root-relative paths present in the index. They cannot establish complete semantic coverage.

## Scenario matrix

Each scenario runs with direct retrieval and workspace retrieval on a small pinned synthetic repository. Regression tests, existing tests and independent acceptance cases run separately. Acceptance test text is excluded from the indexed repository and agent requests.

| Task | Deliberate challenge | Expected outcome |
| --- | --- | --- |
| Pagination | Two-file fix with an incorrect first rounding rule | Correct implementation after candidate failure |
| Cache keys | Coordinate reader and writer and check Unicode case folding | Two-file change accepted |
| Retry cap | Constant value satisfies the new regression but breaks the old suite | Correct implementation after suite failure |
| Signed delta | First test also passes on the original | Replace only the test and retain the patch |
| Negative control | Upper bound fixed but lower bound ignored | Independent acceptance rejects the proposed change |

The evaluator requires the expected agent order, touched paths, execution outcomes, repair count, test requests, acceptance outcomes and unchanged original sources. A red baseline and the two expected negative-control rejections are successes only when the full scenario matches. A timeout or collection failure cannot stand in for an expected assertion failure.

This is deterministic validation of the orchestration and execution machinery. The provider is scripted and already knows fixture edits. These measurements do not estimate the percentage of unfamiliar issues solved by a real model. Before deployment, verify provider behavior on reviewed tasks with an explicit budget and validate staging resource limits, login, recovery, monitoring and rollback.
