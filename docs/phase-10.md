# RepoPilot 10 · Release guide

This cumulative source release includes 9.2 through 10. A direct merge requires the 9.1.1 tree. Keep the ZIP outside the project. Use merge_phase10.py from the extracted ZIP with the destination project root and --dry-run, then repeat without --dry-run. The script checks known file hashes, refuses local edits to target files and writes a sibling backup with a manifest. Keep its printed path. Existing assets with previous hashes may remain unused. For a standalone checkout use the entire extracted tree and skip the merge.

## Mac quick start

1. Stop the old Studio. Start Docker Desktop. Use the existing Python 3.12, Git, uv, Node 22.12+ and npm installation.
2. From the project root run bash verify_phase10.sh. This runs the previous strict suite including a fresh frontend build, Docker tests, API smoke test, PostgreSQL, Redis, four public repositories, the original benchmark and the 50 additional retrieval questions. It also validates the hosted Compose configuration with dummy values. It stops before model calls. No deployment happens.
3. For a fresh validation plus live exercises in one command use bash verify_phase10.sh --live-studio instead. To run just the live part use bash start_gemini.sh --hybrid --studio. The two chat workflows each allow ten chat attempts. The embedding probe adds two requests and each rerank adds at most one embedding batch. Free quota consumption can depend on batch size. If the provider stops, the saved JSON shows completed work. Retry an identical command to reuse available checkpoints. The Studio-only command is bash start_gemini.sh --only studio.
4. Check the selected project's tier and model access in https://aistudio.google.com/projects and https://aistudio.google.com/rate-limit. No free-tier guarantee is possible from the client. Leave billing disabled. Use public, non-sensitive inputs only. Confirm FREE at the hidden-key launcher. Google may review free inputs. Keep both the local link and key private. OpenAI remains separately gated as in Phase 9. The Gemini launcher keeps OpenAI disabled.
5. In Studio use New run → GitHub → Gemini → PyPA sample. Keep the preset issue unchanged to get the independent acceptance check. Enable Semantic reranking, Reuse unfinished stages, Docker and Save history as desired. Read the consent and start. Check the retrieval banner, Evidence, Changes, Tests, review and usage. A static preview has no execution proof. The demo on startup uses scripted replies.
6. For other public repos paste a repository link or a GitHub issue URL. Click Import issue for the latter. Review and edit the first 500 characters before submission. Issue text, code and model output are untrusted. Only approved proposals with supported paths and complete file previews offer Patch. Check it in a disposable checkout of the displayed commit with git apply --check followed by the patch filename. Review the diff and run the project's tests before opening a PR. RepoPilot never pushes, edits your checkout or posts on GitHub.

## What changed

| Phase | Implementation | Limits |
|---|---|---|
| 9.2 | app/rag/workspace.py and repository/index.py prioritize issue paths, read Git blobs in batches and cache unchanged chunks. The main GitHub workflow can fuse Gemini embedding ranks with code search. | Up to 25,000 indexed paths on static Studio requests, 8 MB retrieval budget, 6,000 chunks, up to 24 reranking candidates and ten evidence snippets under the context budget. A shallow clone still transfers repository data. Partial indexes can miss the answer. |
| 9.3 | Studio records run metadata and verified path lessons using PostgreSQL and Redis with separate Gemini scopes. | Local Gemini Docker runs accept only the three reviewed PyPA blobs. Only the exact built-in task gets independent acceptance. Other GitHub tasks stay static. History stores metadata, not a replay of the full diff. |
| 9.4 | app/llm/resume.py caches validated structured responses by model, scope, commit, task, schema and exact inputs. Transient chat failures use paced exponential backoff with jitter, up to three attempts within the workflow limit. | On 429 the session stops. No provider switch. Repeat the same opted-in job to resume. A changed prompt or changed recalled memory causes a fresh request. Successful runs clear stage rows. Incomplete stage rows expire after 24 hours and are pruned on reuse. Git acquisition and tests run again. This is stage reuse, not a distributed job queue. |
| 9.5 | Discover related Python imports and callers with static heuristics, allow up to eight cited edits, export a contextual patch. | No whole-program analysis, new-file creation or automatic merges. |
| 9.6 | app/validation/holdout.py tests 50 additional labeled questions from Requests, Flask and FastAPI. | Lexical retrieval diagnostics only. A hit means an evidence chunk covers the expected definition line. No model, no bug-fix success measurement and no minimum score gate. The set informed ranking development. Reserve fresh tasks for future independent comparisons. |
| 10 | Public issue import, authenticated hosted Studio, HTTPS proxy, image build and manual GitHub Actions workflow. | Single operator, one active job, static hosted proposals, no private repositories, no public Docker execution. |

Paths above are relative to backend. Reports live under backend/storage/validation and the original benchmarks in backend/storage/retrieval. The optional SQLite cache in backend/storage/phase10 may include raw public code, embeddings and unfinished model output. It persists across restarts. Stop Studio before removing this cache if you want to forget it. Keep local storage private.

## Rollback and cleanup

Run python3 inspect_backups.py for a read-only inventory of matching sibling directories in Documents. Each repopilot-before-phase... folder can contain different originals. These are partial backups, not complete project copies. Make a separate full project backup including uncommitted source, personal configuration and any wanted database exports. Retain the latest backup and any older ones needed for chained rollbacks. Move confirmed unneeded older folders to Trash manually. Do not remove the active checkout, .env files, Docker volumes or unfamiliar folders. This installer never cleans up backups.

With the server stopped, use python3 "$stage/merge_phase10.py" . --rollback "/absolute/backup/path" --dry-run from the project root. If clean, repeat without --dry-run. The script restores files from that manifest only. It leaves reports and databases intact.

## Optional hosted deployment

See deploy/README.md. The local scripts never provision a server, link billing, create a GitHub OAuth application or enable public access.
