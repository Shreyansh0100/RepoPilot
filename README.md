# RepoPilot

**Evidence-grounded, multi-agent code investigation and repair proposals.**

RepoPilot turns a repository issue into a reviewable code-change proposal. It pins a Git commit, retrieves relevant source with line-level evidence, coordinates six specialist agents through LangGraph, and optionally validates Python changes in a Docker sandbox before human review.

Built with Python, FastAPI, LangGraph, React, TypeScript, PostgreSQL, Redis and Docker.

[GitHub Actions](https://github.com/Shreyansh0100/RepoPilot/actions) · [Quick start](#quick-start) · [Architecture](#system-architecture) · [Evaluation](#evaluation) · [System design](docs/portfolio/system-design.md) · [Demo guide](docs/portfolio/demo.md)

**Try the failure case.** The [signed delta and boundary examples](docs/agent-recovery.md) show how the system handles a test that passes too easily and a patch that passes its own test while missing a requirement. The [verification guide](docs/verification.md) explains which checks ran.

**Walk through a Python repair.** The [hosted walkthrough guide](docs/release-22.md) explains the public `/showcase` page and its access boundary. The page uses a scripted session-expiry fixture. Local Studio distinguishes retrieved excerpts from those the model actually cited.

## What to look for

- **Follow a Python investigation.** The [experimental local workflow](docs/investigation.md) lets Gemini request committed source, check callers and gather exact quotes before proposing a patch. A scripted example runs without credentials.

- **Trace a decision.** Inspect the source lines behind a diagnosis, then review the patch and test results in Studio.
- **Compare retrieval paths.** The default is v10. Opt-in v15 combines code search, Python relationships and explicit source references. Neural reranking requires separate local models.
- **Challenge a repair.** The opt-in recovery workflow can revise a weak test separately from a patch. Independent checks can still block a plausible change.

[Retrieval experiments](docs/retrieval-evaluation.md) · [Graph traversal](docs/graph-retrieval.md) · [Recovery cases](docs/agent-recovery.md) · [Azure K3s release guide](docs/release-17.md)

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
flowchart TD
    UI["React / TypeScript Studio"]
    AUTH["Local bearer key • or hosted OAuth + HTTPS"]
    API["FastAPI • streamed run API"]
    G["LangGraph • supervisor + six agents"]
    R["Repository index • code retrieval"]
    GIT["Pinned Git commit"]
    M["Provider interface • Scripted / OpenAI / Gemini"]
    T["Docker Python sandbox • local only"]
    S["PostgreSQL • runs + verified lessons"]
    C["Redis • event cache"]
    Q["SQLite • eligible retrieval / resume cache"]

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

**Python investigation.** In a frozen offline comparison across four Python packages, the investigator found the labeled definition in the first five results for **20 of 32** questions, up from 14. Median cold search time increased from 167 to 256 ms. [Method, misses and per-query results](docs/evaluation-21.md).

**Finding the right source.** A paired evaluation used 132 questions across locked snapshots of AnyIO, Pluggy, Tenacity, urllib3 and Uvicorn. A hit means the first chunk includes the target line. Direct search and agent workspace selection use the same questions.

| First-ranked hits | v14 | v15 |
| --- | ---: | ---: |
| Direct search | 79/132 | 118/132 |
| Agent workspace | 74/132 | 115/132 |
| Direct search on human descriptions only | 9/20 | 9/20 |
| Workspace on human descriptions only | 6/20 | 6/20 |

Tracebacks accounted for 30 additional first-place hits on each route. The gains demonstrate source localization when users supply precise clues. The human-description subset showed no improvement. These snapshots are now regression fixtures. See the [evaluation protocol](docs/retrieval-evaluation.md) and [earlier benchmarks](docs/portfolio/evaluation.md).

**Can it find code from a description alone?** On a separate [18-question diagnostic](docs/portfolio/description-results.json) covering IDNA, PyYAML and websockets, offline v10 ranked 7 targets first on both routes. V15 ranked 6 first in direct search and 5 in workspace selection. Both routes found 10 targets in the first ten with v10 and 12 with v15. We retain v10 as the default. The [method and reproduction steps](docs/verification.md) explain why this small comparison cannot establish a general winner.

**Experimental prose search.** On 56 description-only questions across 11 Python packages, v18 placed the definition in the first five direct results 41 times, compared with 35 for v15 and 31 for v10. On the 18 new questions, v18 gained two top-five hits over v15 and lost one first-place hit. [Inspect the results and large-tree failures](docs/prose.md) before choosing a mode.

**Optional local semantic search.** [GrepAI via MCP](docs/grepai.md) adds an independently indexed source of candidates to direct and workspace searches. The comparison checks the real MCP route and records misses and latency. The v18 numbers above do not measure this integration.

**Checking proposed fixes.** Five scripted scenarios exercise both retrieval paths. The expected outcomes are eight accepted repairs and two deliberate rejections where a proposed fix misses a boundary case. This tests workflow behavior with zero model calls. Live model repair accuracy remains unmeasured.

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
