# RepoPilot

**Evidence-grounded, multi-agent code investigation and repair proposals.**

RepoPilot turns a repository issue into a reviewable code-change proposal. It pins a Git commit, retrieves relevant source with line-level evidence, coordinates six specialist agents through LangGraph, and optionally validates Python changes in a Docker sandbox before human review.

Built with Python, FastAPI, LangGraph, React, TypeScript, PostgreSQL, Redis and Docker.

[GitHub Actions](https://github.com/Shreyansh0100/RepoPilot/actions) · [Quick start](#quick-start) · [Architecture](#system-architecture) · [Evaluation](#evaluation) · [System design](docs/portfolio/system-design.md) · [Demo guide](docs/portfolio/demo.md)

## At a glance

| 185 automated tests passed | 83.3% Recall@1 | 44% Recall@1 |
| :---: | :---: | :---: |
| No skips; frontend, backend, storage and Docker checks passed | 24-query development-heavy retrieval benchmark, up from 8.3% | Separate 50-query public-code diagnostic |

**Verified locally:** a scripted repair replay failed on the original code, passed on the candidate, passed the repository test and passed an independent acceptance check — with zero live model calls. These measurements do not establish general autonomous bug-fixing accuracy.

## Studio

<!-- PORTFOLIO_MEDIA_START -->
![RepoPilot Studio: agent workflow, candidate diff and run summary](docs/portfolio/media/studio-overview.png)

_Scripted local demonstration with real Docker regression results; not a live-model repair._

[Animated walkthrough (GIF)](docs/portfolio/media/studio-demo.gif) · [Source evidence](docs/portfolio/media/studio-evidence.png) · [Regression view](docs/portfolio/media/studio-tests.png) · [Agent activity](docs/portfolio/media/studio-activity.png)

The GIF sequences genuine Studio captures. See the [demo guide](docs/portfolio/demo.md) to reproduce it.
<!-- PORTFOLIO_MEDIA_END -->

## What it does

| Capability | Implementation |
| --- | --- |
| Repository intelligence | Read immutable Git objects, index source files and Python definitions, and return evidence with file paths and line ranges. |
| Code retrieval | Definition-aware lexical ranking, issue-focused acquisition, related-file heuristics and optional Gemini embedding reranking. |
| Agent orchestration | Six specialist agents, a stateful supervisor, validated structured outputs and bounded repair loops. |
| Change validation | Exact source-substring checks, cited edits, Python syntax validation, baseline/candidate regression testing and optional repository tests. |
| Memory and observability | PostgreSQL run history and verified path lessons, versioned Redis event caching, SQLite caches for eligible retrieval and unfinished stages, streamed agent traces and usage telemetry. |
| Human review | Side-by-side or unified diffs, evidence, testing status and downloadable eligible patches; no automatic branch creation, push or pull request. |

## System architecture

```mermaid
flowchart LR
    UI["React / TypeScript Studio"]
    AUTH["Local bearer key<br/>or hosted OAuth + HTTPS"]
    API["FastAPI<br/>streamed run API"]
    G["LangGraph<br/>supervisor + six agents"]
    R["Repository index<br/>code retrieval"]
    GIT["Pinned Git commit"]
    M["Provider interface<br/>Scripted / OpenAI / Gemini"]
    T["Docker Python sandbox<br/>local only"]
    S["PostgreSQL<br/>runs + verified lessons"]
    C["Redis<br/>event cache"]
    Q["SQLite<br/>eligible retrieval / resume cache"]

    UI --> AUTH --> API --> G
    G <--> R
    GIT --> R
    G <--> M
    G -->|Optional local test| T
    G <--> S
    S <--> C
    R <--> Q

    classDef entry fill:#172554,stroke:#60a5fa,color:#eff6ff;
    classDef control fill:#312e81,stroke:#a78bfa,color:#f5f3ff;
    classDef storage fill:#164e63,stroke:#67e8f9,color:#ecfeff;
    class UI,AUTH,API entry;
    class G,R,M,T control;
    class GIT,S,C,Q storage;
```

Local Studio can execute reviewed Python code in a resource-limited sandbox. RepoPilot also has a single-operator hosted deployment on an Azure VM using K3s (the latest rollout is not part of the local verification). Its hosted configuration uses GitHub OAuth and HTTPS, permits scripted demos and optional static public-repository Gemini analysis, and deliberately does not expose Docker execution or local repository access.

## Multi-agent workflow

```mermaid
flowchart TD
    P["1. Planner"] --> R["2. Repository"]
    R -->|Source evidence| I["3. Investigator"]
    I -->|Supported diagnosis| S["4. Solution"]
    S --> T["5. Testing"]
    T -->|Valid proposal| V["6. Reviewer"]
    V -->|Approved| O["Proposal ready for human review"]
    T -->|Correctable failure| B{"Repair budget left?"}
    V -->|Rejected| B
    B -->|Yes| S
    B -->|No| H["Needs human review"]
    R -->|No evidence| X["Stop with reason"]
    I -->|Unsupported| X
    classDef agent fill:#312e81,stroke:#a78bfa,color:#f5f3ff;
    classDef pass fill:#064e3b,stroke:#34d399,color:#ecfdf5;
    classDef stop fill:#78350f,stroke:#fbbf24,color:#fffbeb;
    class P,R,I,S,T,V agent;
    class O pass;
    class B,H,X stop;
```

The diagram is the logical progression. Every worker actually returns to the supervisor, which uses the shared workflow state to choose the next node. Each run can request at most three repairs; exhausted budgets and errors terminate instead of looping indefinitely.

## Evaluation

### Retrieval: 24 public-repository queries

Post-cleanup verification on PyPA sampleproject, Requests, FastAPI and Flask (25 December 2026):

| Metric | Baseline | Improved |
| --- | ---: | ---: |
| Recall@1 | 8.33% | **83.33%** |
| Recall@3 | 33.33% | **83.33%** |
| Recall@5 | 41.67% | **87.50%** |
| MRR@20 | 0.2374 | **0.8417** |

The 18 development queries informed the ranking changes. Their top-1 recall rose from 1/18 to 18/18; the six descriptive queries rose from 1/6 to 2/6. This is a small, development-heavy benchmark, not an independent generalization estimate.

### Additional retrieval diagnostic: 50 public-code probes

| Recall@1 | Recall@3 | Recall@5 | Recall@10 |
| ---: | ---: | ---: | ---: |
| 44% | 50% | 58% | 66% |

These probes evaluate definition-line retrieval, not resolved issues. The probe set has informed ranking development, so it is not claimed as an untouched holdout. All figures above are from model-free retrieval. See [evaluation methodology and reproducibility](docs/portfolio/evaluation.md).

### Verified repair replay

| Check | Observed result |
| --- | --- |
| Generated regression against reviewed original snapshot | Failed (expected) |
| Same regression against patched candidate | Passed |
| Repository test on candidate | Passed |
| Independent acceptance | Original failed; candidate passed |
| Live model requests | 0 (scripted provider) |

Mock-provider tests and the scripted replay demonstrate orchestration, validation and reproducibility. They do not establish live OpenAI/Gemini accuracy.

## Quick start

Requirements: Git, Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js 22.12+ with npm and Docker with Compose for integration tests.

From the repository root:

```bash
# Interactive scripted demo; no model account or API key required.
REPOPILOT_ALLOW_PAID=0 bash start_studio.sh
```

Open the private loopback URL printed by the launcher (do not share its session key). The launcher builds the frontend when necessary and can use already-configured local storage. For the reproducible full system setup, start Docker and run verification before launching Studio.

```bash
# Local integration checks
bash verify.sh

# Include GitHub retrieval and scripted replay
bash verify.sh --github

# All release checks, including 50-query diagnostics and hosted Compose validation
bash verify.sh --full
```

Verification downloads locked dependencies and container images and may fetch public repositories. Paid inference remains disabled. Optional real-model execution requires configured credentials and explicit consent; no provider tier or cost is guaranteed.

## Repository layout

```text
backend/
  app/agents/       Specialist agents and supervisor
  app/graph/        LangGraph state and orchestration
  app/repository/   Git acquisition and immutable indexing
  app/rag/          Parsing, ranking, evidence and embedding adapters
  app/llm/          Provider interfaces, budgets and structured outputs
  app/sandbox/      Local baseline/candidate execution
  app/memory/       Durable history and cache-backed recall
  app/studio/       Local and hosted API
  app/validation/   Reproducible checks and optional model exercises
  tests/            Automated tests
  sandbox_image/    Resource-limited local Python worker
frontend/           React / TypeScript Studio with Vite
deploy/             Single-operator container hosting configuration
docs/               Operations, design and historical experiments
verify.sh           Unified verification entry point
start_studio.sh     Local Studio launcher
```

## Engineering boundaries

- Only supported, cited changes are proposed; the source checkout is not automatically modified.
- Python repository execution is local-only and should be used only for reviewed code. Docker resource limits are not a multi-tenant security guarantee.
- Hosted access is single-operator, not a public autonomous coding service.
- Retrieval is bounded and may miss relevant code. Live-model success rates, costs and large-scale load are unproven by the reported tests.
- Paid OpenAI inference requires explicit process-level opt-in. Optional Gemini runs have separate consent and request controls.

[Operations](docs/operations.md) · [Hosting](deploy/README.md) · [Release checklist](docs/release-checklist.md) · [Development history](docs/history/README.md)

## License

No open-source license has been selected. Source visibility does not grant an open-source license; third-party components retain their respective licenses.
