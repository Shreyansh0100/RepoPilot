# RepoPilot

RepoPilot is a local, single-user workspace for investigating code changes. It reads an immutable Git snapshot, retrieves definitions, proposes a diff, tests a candidate in Docker and records a bounded repair history. A proposal stays in memory until you export it. RepoPilot never pushes a branch or opens a pull request.

**Release scope:** local testing and single-operator HTTPS hosting. Hosted mode supports scripted demos and optional static public-repository Gemini analysis; it does not execute repository tests. See [deployment instructions](deploy/README.md).

**Start here** · [Setup and operations](docs/operations.md) · [Demo and interview guide](docs/demo-and-interview.md) · [Retrieval methodology](docs/history/phase-8.6.md)

## Try it without OpenAI credits

On macOS or Linux install Git, Python 3.12, uv, Node 22.12+ with npm and Docker with Compose. Start Docker. From the project root run

```bash
bash verify.sh --github
REPOPILOT_ALLOW_PAID=0 bash start_studio.sh
```

Verification installs locked dependencies, builds Studio in a temporary directory, starts local storage, creates a sandbox and history API image, runs tests and exercises four public projects. It makes network requests for packages, container images and GitHub sources. Omit --github to skip upstream checks. The private Studio address changes on each launch. Keep the entire link private.

## Architecture

```mermaid
flowchart TD
  UI[React and TypeScript Studio] --> S[Authenticated loopback FastAPI stream]
  S --> G[LangGraph supervisor]
  G --> P[Planner]
  P --> R[Repository agent]
  Git[Committed Git blobs] --> R
  R --> I[Investigator]
  I --> D[Solution and diff]
  D --> T[Testing agent]
  T --> B[Optional Docker regression and suite]
  B --> V[Reviewer]
  T -->|Preview| V
  T -->|Test failure within budget| D
  V -->|Rejected within budget| D
  V -->|Approved| O[Proposal for human review]
  G -->|Optional events| DB[(PostgreSQL)]
  DB --> C[(Redis cache)]
  S --> M[Session counters and traces]
```

The diagram shows the logical flow. The supervisor selects each next node. Unsupported evidence, resource limits and failed reviews can stop a run early. The separate history API image serves health and read-only history routes. Studio runs on the host so the API container needs no Docker socket.

## What is measured

| Check | What it demonstrates |
|---|---|
| Studio demo | Scripted proposals, a failed first attempt and a repair visible in the trace |
| Public retrieval benchmark | Definition-line rankings on 24 queries across four current Git commits |
| Sample replay | Scripted edit of reviewed PyPA source plus real Docker regression, upstream test and independent acceptance |
| SDK tests | Structured response parsing through a loopback mock, with fake credentials |
| Live model evaluation | Separate, optional and disabled by default |

The [recorded Phase 8.6 experiment](docs/history/phase-8.6-results.json) used four source distributions in local snapshots. Top-1 definition retrieval rose from 3/24 to 20/24. The 18 development queries informed ranking choices. Only 2/6 additional plain-English queries ranked first. The small sample and repository limits constrain generalization. Run the benchmark to obtain current results.

## Project map

- backend/app/repository and rag read Git objects, split source and score evidence.
- backend/app/agents and graph handle structured decisions, retries and repair budgets.
- backend/app/sandbox and backend/sandbox_image compare the original and proposed code.
- backend/app/memory stores run metadata and retrieves previously verified paths.
- backend/app/studio and frontend/src provide the interactive inspector.
- backend/app/validation contains local checks and the separate live-provider exercises.

## Trust boundaries

Treat repositories and model output as untrusted. Use Docker execution only for code you have reviewed. Review exported diffs before applying them. The sandbox is a resource-limited local test runner, not a public arbitrary-code service. Keep loopback ports private. Never commit credentials, data volumes or session links. Phase 9 requires an explicit process-level opt-in for any billable model client. Older guides that describe key-only setup predate this change.

## Evaluation and limitations

Run `bash verify.sh --full` for the current release gates, including 50 additional offline retrieval queries. Reports are written under `backend/storage/validation/`. Retrieval recall measures evidence ranking, not issue resolution. Scripted demos and mock-provider tests are not live-model success measurements. No general autonomous issue-resolution rate is claimed. The hosted service is owner-only; recruiters cannot sign in unless the operator changes the deployment policy.

## License

No open-source license has been selected yet. The repository is source-visible only until its owner chooses and adds a license. Third-party components retain their respective licenses.
