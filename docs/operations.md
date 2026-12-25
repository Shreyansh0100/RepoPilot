# Local operations and verification

Run commands from the project root unless stated otherwise. Install Git, Python 3.12, uv, Node 22.12+ with npm, and Docker with Compose. Start Docker Desktop before running the verifier.

| Task | Command |
|---|---|
| Launch local Studio (builds UI if missing) | `bash start_studio.sh` |
| Run local integration checks | `bash verify.sh` |
| Include public GitHub benchmark and replay | `bash verify.sh --github` |
| Run complete release checks, including hosted Compose validation and 50 retrieval probes | `bash verify.sh --full` |
| Open optional Gemini Studio | `bash start_gemini.sh --only studio` |
| Optional live Gemini evaluation and Studio | `bash start_gemini.sh --hybrid --studio` |

The verifier deliberately disables paid inference. It may still need internet access for dependencies, images and public repositories. It does not deploy anything. Optional live Gemini commands require a separately confirmed provider tier and user consent; the client cannot guarantee free usage.

Stop Studio with Ctrl+C. Keep credentials, the full local Studio URL, Docker volumes and local reports private. Do not remove `backend/.env.phase7` or change Compose project/volume names on an existing setup. `backend/storage/` contains private local retrieval reports, validation results, cached code/chunks, vectors and unfinished model stages. Back it up before removing it and stop Studio first. Frontend `dist/`, coverage and lint/test caches can be regenerated.

See [deployment instructions](../deploy/README.md) for the existing hosted setup and [development history](history/README.md) for older phases.

## Verification stages

1. Rebuild the React frontend and run TypeScript in a clean temporary directory. A fresh Git checkout without dist receives that build. The generated frontend build is ignored by Git.
2. Sync the Python lock and lint the backend.
3. Initialize missing Phase 7 credentials only on a fresh setup, start PostgreSQL and Redis, migrate and rebuild the sandbox. A missing credential file for an existing database requires restoring the original credentials.
4. Run the entire test suite with both integration flags. A skipped test stops verification. Two saved scripted runs verify PostgreSQL events, recall and a Redis hit.
5. Build the non-root API image from a hash-locked requirements export and application Python/SQL files. The ephemeral Compose check starts Uvicorn, confirms readiness, checks rejection without a token and authenticates a storage health request.
6. With --github, compare rankings using the same commit per project. Then clone PyPA sampleproject independently. Reject changes to the three reviewed Git blobs before running any repository tests. Limit the snapshot to the helper, package initializer and test module. Exercise the actual graph with scripted responses. The expected original regression fails, the proposed edit passes, the upstream test passes and the independent contract fails before and passes after.

The GitHub benchmark stores JSON in backend/storage/retrieval. It records separate development and descriptive groups. Upstream drift, Git connectivity or a strict ranking failure stops the script. See the last printed stage. Re-run bash verify.sh --github after fixing the cause. Never disable TLS checks. Use bash verify.sh to isolate local failures.

## Session controls

Studio listens on 127.0.0.1:8765. Only the session bearer key unlocks API calls. Open Settings → Session activity → Latest trace to see step times and outcomes. GET /studio-api/metrics requires the same authorization. Each stream has an X-Trace-ID, and each event carries trace_id. The process retains counters and 20 traces, refreshed in Settings every five seconds. Workflow completion logs contain identifiers, timing and outcomes. They exclude source, issue, model output and credentials. The separate launcher prints a private browser link, so never share full terminal logs.

The single-process guard accepts one active run and up to 12 starts per rolling minute. JSON requests are limited to 16 KiB with a 10-second read deadline. Invalid fields return a generic 422. A workflow has a 300-second cooperative deadline. Timeout, failure and browser cancellation release the slot. Uvicorn has a 15-second graceful shutdown window. Blocking Git or database work in a thread can finish after cancellation. This is a local application, with no distributed quota or multi-user isolation.

Paid clients require both an API key and REPOPILOT_ALLOW_PAID=1 at process launch. Keep it unset or set to 0 for free operation. Studio also requires consent for each real model workflow. The test fixture uses a fake key and temporary loopback server. No live chat or embedding quality is implied. A request count is not a spending cap.

## Optional local deployment

The default verifier builds and tests the read-only API in a disposable container. Studio continues to run on the host. To keep the API running after a successful verification, from backend run

```bash
docker compose --env-file .env.phase7 -f compose.phase7.yaml -f compose.phase9.yaml up -d --wait api9
curl -fsS http://127.0.0.1:8879/api/v1/health/ready
```

The API uses the same local PostgreSQL and Redis services and the RP7_TOKEN history credential. Its filesystem is read-only except temporary storage. The service has no Docker socket, host project mount or model credentials. Readiness indicates the API process is ready. The authenticated history health check tests its dependencies. For a refresh, rebuild with bash build_api9.sh and repeat Compose up. To stop only the API, run docker compose --env-file .env.phase7 -f compose.phase7.yaml -f compose.phase9.yaml stop api9. Do not remove the database volume.

## CI and release

Push and pull request jobs build and test locally on a hosted Linux runner. Weekly and manual jobs also check live GitHub sources. A successful manual run from main exports the API image as a short-lived artifact. Deployment stays manual. No cloud resources are provisioned. CI usage depends on your GitHub plan. No Git commands that publish changes run during local verification.

## Troubleshooting

- A blocked port usually means a second Studio is already running. Stop it or use bash start_studio.sh --port 8766.
- If a Docker stage fails, check docker info, free disk space and the Compose logs for the failing service. Never paste credentials or a full Compose configuration.
- For a changed PyPA blob, review the upstream code before updating the allowlist. Do not remove that check to get a green run.
- If the final benchmark fails, inspect errors, checks_failed, target lines and truncation in the newest report. Distinguish missing definitions from ranking changes.
- Stop Studio with Ctrl+C. Interrupted saved runs can be reconciled with the Phase 7 recovery command only after confirming no other workflow is active.
