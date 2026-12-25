# Phase 5 — LangGraph orchestration

From the extracted archive, run the following commands on macOS with Git, Python 3 and uv installed.

```sh
python3 merge_phase5.py ~/Documents/Repo_Pilot --dry-run
python3 merge_phase5.py ~/Documents/Repo_Pilot
cd ~/Documents/Repo_Pilot/backend
uv sync --locked
uv run pytest -q
uv run ruff check .
uv run python -m app.graph.cli --demo
```

The archive also works independently. To try it without merging, enter the extracted backend directory and run the last four commands. The demo creates a temporary Git commit, so your checkout needs no commits for this exercise. The merge adds 16 files and updates two dependency files. Modified destinations stop the preflight. Compare any reported conflict against the archive before integrating your changes. Backups are saved alongside your project. For rollback, restore the saved dependency files and remove only the added files listed in changes.txt after checking for subsequent edits. Run uv sync --locked again.

## Read one run

The demo uses a real compiled LangGraph and scripted model outputs. In app/graph/demo.py the example function subtracts instead of adding. A first proposal uses abs(a + b), which fails for negative sums. The scripted reviewer rejects that proposal. Look at repair_history, then compare the second diff with the regression test. Try --demo --max-repairs 0 to stop at the first rejection with exit code 2.

Open app/graph/state.py to see the shared state and validated model responses. In app/graph/workflow.py each worker returns just the fields it changes. LangGraph merges them and returns control to the supervisor. The trace records workers only. The graph is rebuilt per invocation with a pinned repository and provider. No state is persisted between runs.

| File under app/agents | Responsibility |
| --- | --- |
| supervisor.py | Route deterministically and enforce repair limits. |
| planner.py | Ask for investigation steps and a search query. |
| repository_agent.py | Retrieve up to six distinct Phase 4 excerpts using local TF-IDF and the issue. The byte budget applies to paths and content only. |
| investigator.py | Require findings grounded in valid excerpt IDs. IDs verify references, not factual accuracy. |
| solution_agent.py | Request exact replacements against the original evidence, including feedback on retries. |
| testing_agent.py | Reject ambiguous, overlapping or uncited edits. Parse proposed Python in memory, create a display diff and request a test plan and example test. Other languages get text checks only. |
| reviewer.py | Request a separate model judgment on the changes and test proposal. |
| common.py | Select the state fields sent to the Phase 2 provider and instruct it to treat source as untrusted. |

The two package markers allow imports. app/graph/cli.py handles source selection and JSON output. tests/test_workflow.py covers the graph using simulated model responses, including errors and exhausted retries. Study test_syntax_feedback_reaches_solution to see the difference between a failed static check and a reviewer rejection.

## Real issue

Set OPENAI_API_KEY and an accessible LLM_MODEL in backend/.env. Use only repositories you have permission to send. From backend, point --local at a Git repository with committed code. Replace --local .. with --github https://github.com/OWNER/REPO to use a public GitHub repository.

```sh
uv run python -m app.graph.cli --local .. --live --max-repairs 1 "Describe the specific bug here, including function names"
```

This sends the issue and selected committed source to the configured model. Credentials can appear inside regular files. Review the repository first. Keep JSON output private. The supervisor, retrieval and static checks run locally. Five structured model requests are typical for a successful first pass, plus up to three per repair, before provider retries. The default is two repairs, with a maximum of three.

The CLI returns 0 for proposal_ready, 2 for insufficient_evidence, needs_human_review or a handled graph failure, and 1 for setup failures. Inspect status before trusting any partial output. A diff is a preview against existing cited files only. No patch is written, no repository tests or generated tests are run, and approval is a model opinion. Phase 6 will address isolated execution. For now tests_executed is always false.
