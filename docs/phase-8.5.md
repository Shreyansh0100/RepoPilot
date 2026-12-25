# Phase 8.5 · Validate a live RepoPilot workflow

The two exercises use public Python projects. No changes are pushed, committed or applied to those projects. Both tasks are requested enhancements. They do not claim to be reported upstream bugs.

## 1. Merge and check without spending API credits

Stop Studio with Ctrl+C. Keep Docker Desktop running. From the extracted ZIP folder run these commands.

```sh
python3 merge_phase85.py ~/Documents/Repo_Pilot --dry-run
python3 merge_phase85.py ~/Documents/Repo_Pilot
cd ~/Documents/Repo_Pilot
bash verify_phase85.sh
cd backend
uv run python -m app.validation inspect sample
```

Expect 109 tests with the Phase 7 database and Docker integration flags enabled by the script. The two Studio assets with new hashes are included, so no npm install is required. A clean re-run should show zero changes. Conflicts are checked before writes. If a local file differs, compare it before merging. To roll back, restore the backed up files and remove only the listed new additions after checking for later edits. Old hashed build files are left untouched. Preserve .env and .env.phase7.

Inspect fetches a temporary bare Git repository and verifies the target file and Python symbol. It stores the URL, commit and task in backend/storage/validation. Review the pinned code on GitHub using the printed commit. Run repeats the clone and refuses a different snapshot before calling the model. Reinspect after reviewing upstream changes. A GitHub account or token is unnecessary for these public URLs. No automatic repository installation takes place.

## 2. Configure the OpenAI API privately

Open [API billing](https://platform.openai.com/settings/organization/billing/overview) to verify that your project can make paid requests. ChatGPT and API billing are separate. Create a project key at [API keys](https://platform.openai.com/api-keys). Do not send it in chat or put it in the frontend, an issue, screenshots, logs or shell commands.

From backend, run configure once if you need a new key. If doctor already reports configured and you want that existing key, skip configure.

```sh
uv run python -m app.validation configure
uv run python -m app.validation doctor
```

Paste the key only at the hidden prompt and press Return. The helper creates backend/.env.openai with permissions 600, refuses to overwrite it, and sets gpt-5.4-mini and a 10-request limit. Your .env remains untouched. Process environment values override .env.openai, which takes precedence over .env. An existing exported key can be used directly. To change the file later use a private editor. Check git ignore rules with git check-ignore .env.openai from backend. Never stage your credentials. Restart Studio after changes. Doctor checks configuration presence and the local Docker image. It does not authenticate the key.

## 3. Make one small paid request

```sh
uv run python -m app.validation probe --live
```

Expect structured_output true, requests 1 and reported token counts. This exercises the same chat model, structured tool schema, LangChain parsing and validation as the workflow, without sending repository content. If it fails, resolve the error before proceeding. The later steps make additional paid calls.

## 4. First real task with an independent check

[PyPA sampleproject](https://github.com/pypa/sampleproject/blob/main/src/sample/simple.py) contains the small add_one example. The requested feature is an optional keyword-only step argument with a default of one. Keep the old one-argument behavior.

```sh
uv run python -m app.validation run sample --live --sandbox --repairs 1
```

Use --sandbox only on reviewed code. The model receives the issue, selected code excerpts, relevant context and possibly failure output. The sandbox receives eligible committed Python files. Docker isolation and a green test do not establish general correctness. No generated code runs directly on the host. If you only want a proposal, omit --sandbox. A subsequent sandbox run incurs a fresh set of model calls.

Look for proposal_ready, passed true and the expected changed path. Check execution for a failing original and passing candidate. If an existing test suite is discovered, it must also pass. Acceptance independently repeats a fixed test against the same original and proposed trees. It checks the default, positive, zero and negative steps and rejects a positional second argument. A passing model-generated test alone does not satisfy the independent check. Inspect the diff yourself. If scope is unexpected_files, review the target path before asking for a new proposal.

Reports under backend/storage/validation/<random-id>.json contain commit, mode, stage names, timing, usage, status and checks. The diff and a bounded feedback preview print separately in Terminal. Keep them private. Exit 2 means the requested validation did not pass. CLI validation runs do not write Phase 7 memory. This avoids learning from repeated benchmark runs. Use Studio with history enabled to verify persistence.

## 5. Larger repository, static preview

```sh
uv run python -m app.validation inspect requests
uv run python -m app.validation run requests --live --repairs 0
```

Review [Requests utilities](https://github.com/psf/requests/blob/main/src/requests/utils.py). The task targets get_encoding_from_headers and proposes a UTF-8 default for application/problem+json. Check the diff for explicit charset precedence and preserved text and JSON behavior. This exercise validates model orchestration and target-file scope. The minimal Python image lacks the full project dependencies. Static success does not establish runtime behavior.

## 6. Repeat through Studio

```sh
cd ~/Documents/Repo_Pilot
bash start_studio.sh
```

The opening example is scripted. Select New run, GitHub and PyPA sample or Requests. Verify the URL and issue, choose the repair limit, optionally enable history, review data sharing and explicitly authorize the paid request. Docker starts off for GitHub runs. Enable it only for reviewed compatible projects. The browser uses current HEAD. Only the validation CLI enforces the inspect snapshot and separate acceptance suite.

Expand Model usage for request timings, token counts and estimated USD. Review Changes, Evidence, Tests and the repair activity. If you saved a successful sandbox run, inspect Run history and Memory. Repeat a related saved issue on the same repository to exercise recall. A repeat is another paid run. Usage is part of the current run export, not the Phase 7 database history. Never share a raw Studio export or private launch link.

## 7. Limits and failure diagnosis

- Every live graph invocation creates a fresh provider. LLM_CALL_LIMIT limits structured request attempts including transient retries. Default 10. The first successful path typically takes five model requests. Model output is bounded separately by LLM_MAX_OUTPUT_TOKENS. These controls do not enforce a monetary budget. Separate embeddings and standalone tool demos are outside this meter.
- The meter uses reported usage. Standard GPT-5.4 mini rates configured in app/llm/meter.py are USD 0.75 per million uncached input tokens, 0.075 cached and 4.50 generated. Pricing may change. Missing usage or unpriced models return null. Compare the [official model page](https://developers.openai.com/api/docs/models/gpt-5.4-mini) and [API usage](https://platform.openai.com/usage). Project charges can differ.
- AUTH means check the key and environment precedence. QUOTA means check API billing and project limits. MODEL_ACCESS means check model availability and permissions. RATE_LIMIT means wait before retrying. BAD_REQUEST can indicate incompatible model parameters. CONNECTION means check connectivity or timeouts. See [OpenAI error codes](https://developers.openai.com/api/docs/guides/error-codes).
- REPOSITORY_ERROR means inspect failed. Try git ls-remote https://github.com/pypa/sampleproject.git HEAD. Check Git, network and trusted certificates. Do not disable TLS verification. The Git helper deliberately excludes global credentials and proxy settings.
- SANDBOX_UNAVAILABLE means check docker info and docker image inspect repopilot-sandbox:6. To rebuild from backend use docker build -t repopilot-sandbox:6 ./sandbox_image. A test_error can mean missing dependencies, a bad import or no tests collected.
- CALL_LIMIT or needs_human_review means inspect the trace, diff and feedback. Do not blindly retry. A live model may choose an invalid edit, cite the wrong evidence or write weak tests. Keep any shared diagnostics to sanitized status codes, totals and test outcomes.

## Source tour

app/validation/cases.py holds the two exercises and acceptance test. app/validation/__main__.py orchestrates inspection, secret setup, the smoke test, validation and reporting. app/llm/providers/openai.py captures usage from the raw message while validating structured output. app/llm/meter.py accounts for attempts and pricing. app/graph/workflow.py returns usage and sanitized hints. The repository agent prioritizes exact file references. Studio exposes example metadata, the request limit and a usage panel. tests/test_validation.py uses a local simulated OpenAI endpoint to test the installed SDK without spending credits.
