# Studio operations and release checklist

Scope: single-operator, one Python process. The hosted wrapper still owns OAuth. All three endpoints require Studio authentication. No anonymous probe or new public port was added. The separate history API keeps its own lifecycle checks.

## Health and incident triage

| Endpoint | Interpretation | Next action |
| --- | --- | --- |
| GET /studio-api/live | HTTP 200 means the authenticated handler can respond | Check process and proxy if unavailable. A 401 means authentication is required. |
| GET /studio-api/ready | HTTP 200 ready, HTTP 200 degraded for Redis, HTTP 503 for absent database configuration, storage failure, unexpected schema or timeout | Check PostgreSQL connectivity and schema 1. Check Redis on degraded. A local demo without persistence can still run. |
| GET /studio-api/metrics | Existing counters and 20 trace summaries plus operations | Match the X-Trace-ID to the stream. Inspect busy, limited, duplicate, timeout, overflow and slow_send. |

Readiness checks persisted history, not model availability. Concurrent probes share a single background check. Cache lifetime is five seconds and a waiter stops after six seconds. A running database thread can outlive its waiter. No database migration is triggered by a probe.

The operations object exposes workflow p50, p95 and p99 for the latest 100 finished streams, plus per-agent p95 across the latest 100 completed steps per agent. These are nearest-rank milliseconds, including failed workflows. Very small samples give unstable percentiles. Provider usage contains counters since process start. No prompts, credentials, model output or source paths are added to metrics.

## Handling incidents

- One workflow is admitted at a time. A busy 409 and rate-limit 429 occur before a new workflow starts. Respect Retry-After.
- POST /studio-api/run accepts an optional Idempotency-Key containing 8 to 128 ASCII letters, digits, periods, underscores, hyphens or colons. Generate a fresh random key per logical run. Reuse it for a transport retry only. A duplicate 409 means the request was previously admitted. Check status before starting again. A key survives failure or cancellation for ten minutes from admission. Only a digest is retained. No response replay, durable guarantee or automatic browser key generation is provided.
- After three transient provider operation failures without an intervening success, the next structured call to that provider is rejected for 60 seconds. After cooldown, one probe is allowed. Success resets the state. Failed transient probes restart cooldown. Input, quota and authorization errors do not count toward this threshold. Existing SDK retry policies, consent, quota stops and resume logic remain in force.
- Check operations.providers for retry_after_s. Do not rotate keys or switch providers automatically to bypass a quota. Operator intervention may be needed for a halted Gemini session.
- A queue overflow ends the stream with an error. Up to 64 normal events can wait, with reserved room for an error and closure. A send stalled for 15 seconds triggers cancellation at the ASGI boundary. A proxy may buffer separately.
- Cancellation cannot forcibly terminate running Python threads or revoke an already dispatched provider request. Check usage and history before a manual retry.

## Optional process configuration

| Setting | Default | Scope |
| --- | --- | --- |
| RP13_PROVIDER_SECONDS | 240 | 1 to 300 seconds per structured Studio provider operation, including retries. The existing 300 second workflow deadline also applies. |
| RP13_STOP_AFTER_TOKENS | 0 | Zero disables this additional threshold. Values 1 to 10000000 stop the next metered attempt once reported input plus output reaches the threshold. Missing usage blocks the next attempt when enabled. |

The threshold is retrospective. One request can exceed it. This is not a hard spending cap. Embeddings, direct CLI calls and tool demos are outside these Studio controls. Hosted containers must explicitly receive any override. No Compose or cloud configuration was changed.

## Release discipline

1. Run the supplied isolated tests. Preserve the current release and backups. Review the staged diff.
2. Merge locally only after all checks pass. Keep the previously deployed revision and existing retrieval mode until a separate rollout decision.
3. Before rollout, reproduce the deployment in staging. Verify login, expired-session rejection, demo streaming, persistence, degraded Redis, cancellation, memory limits, and restart recovery. Never direct load tests at the live deployment.
4. For rollback, restore the prior image and configuration. No schema change is required by this patch. If the local commit is already shared, prefer a reviewed Git revert over rewriting history.

Do not increase worker count without replacing process-local sessions, admission, replay protection, breaker state and metrics with coordinated mechanisms. The synthetic burst is a concurrency regression test. It does not measure network throughput, user capacity or model performance.
