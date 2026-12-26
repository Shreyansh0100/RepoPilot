# RepoPilot

**A Python debugging assistant for developers who know where a bug might be.**

Give RepoPilot a public GitHub repository, a Python file, a function or line range, and the expected behavior. In [Targeted Python repair](docs/targeted-repair.md), the LangGraph workflow checks the selection against related source, proposes a scoped diff and drafts a regression test. If it identifies a different likely location, it asks for confirmation before proposing a change there.

[Try the scripted walkthrough](https://repopilot.indonesiacentral.cloudapp.azure.com/showcase) · [Targeted repair guide and test results](docs/targeted-repair.md)

Hosted Studio proposes changes for human review. Local Docker checks can compare the original and patched code on supported examples. A suggested location can be wrong, and passing a test only covers the behavior it checks.

[Watch the Studio demo](docs/portfolio/media/studio-demo.gif) · [Run locally](#quick-start) · [Architecture](#system-architecture) · [Results and limitations](#evaluation) · [GitHub Actions](https://github.com/Shreyansh0100/RepoPilot/actions)

**Stack** — Python, FastAPI, LangGraph, React, TypeScript, PostgreSQL, Redis and Docker. The hosted configuration targets Azure K3s.

## Inside an investigation

- **Find the code.** Search committed files or let the experimental [Python investigator](docs/investigation.md) follow symbols and callers. Gemini selects evidence IDs and line ranges. Python extracts the quoted lines from the snapshot.
- **Inspect the decision.** Studio separates retrieved excerpts from citations. Matching a quote verifies where it came from. A reviewer still checks whether it supports the explanation.
- **Challenge the patch.** Compare the failing baseline with the candidate and inspect [a case where independent acceptance blocks a fix](docs/agent-recovery.md). The developer controls whether to apply the patch.

The [hosted walkthrough](docs/release-22.md) uses a fixed example. The interactive investigator and Docker execution run locally. [System design](docs/portfolio/system-design.md) · [Verification rules](docs/verification.md)

## Studio

<!-- PORTFOLIO_MEDIA_START -->
![RepoPilot Studio: agent workflow, candidate diff and run summary](docs/portfolio/media/studio-overview.png)

_Scripted local demonstration with Docker regression results._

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

The offline experiment asks whether a plain-English question returns a labeled Python definition. It compares two search tools inside the optional investigator on the **same 32 questions across four pinned packages**. A hit must cover the target file and line.

| Measure | Lexical fallback | Definition index |
| --- | ---: | ---: |
| Correct first result | 7/32 | 11/32 |
| Correct result in the top five | 14/32 | 20/32 |
| Mean reciprocal rank at eight | 0.3060 | 0.4357 |
| Median cold lookup on the original test host | 167 ms | 256 ms |

The index gained seven top-five hits and lost one. Five gains came from charset-normalizer. Twelve targets still missed the top five. The questions were written with source knowledge and now serve as regression tests. These numbers measure source lookup only. [Method and per-package results](docs/evaluation-21.md) · [Raw ranks](docs/portfolio/phase21-results.json)

**Live investigation.** In one LangChain Core trial, Gemini located and cited the definition of `trim_messages`. Earlier attempts encountered a provider error and rejected citations. This is a debugging example. There is no measured live repair success rate.

**Repair checks.** In ten scripted runs across five cases and two retrieval paths, eight proposals passed and two deliberately incomplete fixes went to human review. Scripts supply the proposed edits, so this tests verification and control flow. [Recovery fixtures](docs/agent-recovery.md)

**Why keep a lexical default?** In a separate 18-question developer trial on packaging, redis-py and Pydantic, adding GrepAI via MCP left top-five hits unchanged at 4/18 on both direct and workspace paths. This observation comes from local run logs. The raw transfer reports are outside this repository. [Semantic search](docs/grepai.md) · [Graph retrieval](docs/graph-retrieval.md) · [Earlier ranking comparisons](docs/prose.md) · [Release audit](docs/release-audit.md)

## Quick start

Requirements: Git, Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js 22.12+ with npm and Docker with Compose for integration tests.

From the repository root:

```bash
# Interactive scripted demo; no model account or API key required.
REPOPILOT_ALLOW_PAID=0 bash start_studio.sh
```

Open the private loopback URL printed by the launcher (do not share its session key). The launcher builds the frontend when necessary and can use already-configured local storage. For the reproducible full system setup, start Docker and run verification before launching Studio.

```bash
# Focused development checks, then optional ranking comparisons
bash scripts/check_retrieval.sh quick
bash scripts/check_retrieval.sh release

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
