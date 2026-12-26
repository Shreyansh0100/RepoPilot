# Python source localization

## Question and result

Can the investigator find a function from a plain-language description without an external index? We compared the Phase 20 R2 lexical search fallback with the new definition index. Each query ran with the same package sources and no external tools or model calls. The default v10 retriever is unchanged. The new index is part of the opt-in Python investigator.

| Python distribution | Questions | Previous top 5 | New top 5 |
|---|---:|---:|---:|
| coverage | 8 | 4 | 4 |
| tiktoken | 8 | 7 | 7 |
| charset-normalizer | 8 | 1 | 6 |
| langchain-core | 8 | 2 | 3 |
| Total | 32 | 14 | 20 |

Top-one hits went from 7 to 11, top-three from 12 to 14 and MRR@8 from 0.3060 to 0.4357. Seven top-five gains and one loss give a two-sided paired sign test p-value of 0.0703, assuming independent queries. Within-package questions may be correlated. Five gains came from one package. In LangChain Core, the configuration combination question dropped from rank 2 to 8. Twelve questions still missed the top five. Median per-query cold time rose from 167 to 256 ms on the build host. A second run reproduced all ranks. Timing varies with hardware.

## Scope and scoring

The [questions](../backend/app/validation/queries21.txt) and [source fingerprints](../backend/app/validation/freeze21.json) were frozen before scoring. These are author-written, source-informed questions on four packages outside the earlier evaluation sets. They are not externally reviewed user queries. The 250 Python files are installed wheel sources, without full repository tests, documentation or native modules. Treat these cases as regression fixtures after this release.

A separate AST pass finds one unique definition line in the labeled file. Only the question and source inventory reach the ranker. A hit requires the correct path and a returned interval containing that line. Alternative valid locations may be scored as misses. A missing rank receives zero reciprocal credit. There are no exclusions for unsuccessful searches. Source drift or ambiguous labels stop the evaluation. Each query constructs a fresh toolkit and the order alternates. The candidate uses a definition-based unit instead of generic chunks, so this comparison measures the combined effect of segmentation and scoring. The release threshold is at least one additional top-five hit and no loss in aggregate top-one hits. It is an engineering regression check, not a significance test.

[Full first-run report with per-question ranks and timing](portfolio/phase21-results.json)

## Reproduce

From backend run `uv sync --locked` then `uv run --locked python -u -m app.validation.phase21`. Reports go to storage/validation. The offline runner disables MCP in both arms. It does not estimate live model accuracy, end-to-end latency, paid cost or repair success. An optional interactive `--live 25` sends one public package question and excerpts to Gemini after billing confirmation. Check the saved target retrieval and citation separately from the answer. Count abstentions and failures when summarizing trials. Record every run to avoid selection bias.

For a new Git checkout, prepare a local JSON manifest with keys `checkout` (absolute local path), `commit` (full pinned SHA) and `questions` (an array of three-string arrays containing question, relative Python path and unique function name). Run `uv run --locked python -m app.validation.phase21 --git /absolute/path/questions.json`. Prefer labels from an independent reviewer, frozen before running. The runner reads committed source without importing it. Reports from custom checks have no acceptance threshold. Do not commit reports containing private queries.

## Changes and limitations

The investigator ranks Python definitions using identifier, enclosing scope, docstring, path and body matches with corpus-frequency weighting. Verified semantic hits can be interleaved when a local MCP snapshot is present. Exact symbols keep their existing route. The benchmark does not score the combined MCP route.

When a diagnosis mentions a specific identifier and the evidence contains one identifiable definition, a missing definition citation can trigger a correction within the original decision budget. If unresolved, human review is required. The check uses visible text and cannot prove binding or semantic correctness. No citations are silently added. Separate Docker checks replay five scripted tasks, including two multi-file edits and a deliberate acceptance failure. The scripted agent knows the planned edits, while acceptance tests stay outside its inputs. Those checks exercise orchestration and gating.
