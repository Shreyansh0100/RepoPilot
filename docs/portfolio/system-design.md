# RepoPilot | System design

## Design goal

Produce a bounded, reviewable change proposal for one issue on one immutable repository snapshot. The system separates retrieval, agent decisions, local execution and persistence. It favors explicit evidence and a failed/needs-review outcome over unsupported edits.

## Component architecture

```mermaid
flowchart TD
    subgraph Studio["Entry points"]
        L["Local browser + temporary bearer key"]
        H["Hosted browser + GitHub OAuth<br/>HTTPS"]
        CLI["CLI and verification scripts"]
    end
    L --> API["FastAPI Studio API"]
    H --> API
    CLI --> G["LangGraph state machine"]
    API --> G
    API --> RT["Runtime<br/>request limits, cancellation, metrics"]
    G --> AG["Planner / Repository / Investigator<br/>Solution / Testing / Reviewer"]
    AG --> IDX["Git snapshot + AST-aware chunks<br/>lexical retrieval / optional reranking"]
    IDX --> SNAP["Committed Git blobs"]
    AG --> LLM["Structured model interface<br/>scripted demo · OpenAI · Gemini"]
    AG --> VAL["Cited edit validation"]
    VAL -->|Local, opt-in| BOX["Docker test runner<br/>original vs candidate"]
    G --> DB["PostgreSQL · durable run events and lessons"]
    DB <--> REDIS["Redis · versioned event cache"]
    IDX <--> SQL["SQLite · optional chunk/vector cache"]
    LLM <--> RES["SQLite · eligible incomplete stages"]
    G --> API
    API --> UI["Evidence / diff / test result / review"]
```

The hosted path is separate from local execution. The repository includes a Docker Compose / Caddy deployment configuration; the operator also deployed the application on an Azure VM using K3s. This design describes the application trust boundary, not an independently verified current cluster topology. Its OAuth wrapper authorizes one configured GitHub user; secure session cookies expire. The hosted Studio rejects local sources, Docker tests and non-demo OpenAI jobs. No Docker socket is mounted in that service. The separate local history API exposes health and authenticated read-only history routes.

## Request lifecycle

```mermaid
sequenceDiagram
    actor U as Operator
    participant UI as Studio
    participant API as FastAPI
    participant G as Supervisor
    participant R as Repository / RAG
    participant M as Model interface
    participant T as Local Docker runner
    participant DB as Optional memory

    U->>UI: Select snapshot / public issue and mode
    UI->>API: Validated job + explicit live consent if needed
    API->>G: Start bounded workflow
    opt Persistence enabled
        G->>DB: Recall eligible paths; begin run
    end
    G->>M: Create plan
    G->>R: Retrieve cited evidence on pinned commit
    R-->>G: Numbered excerpts + index coverage
    G->>M: Diagnosis and exact edits
    G->>G: Validate citations, source and Python syntax
    opt Local, reviewed code and Docker enabled
        G->>T: Test original and proposed trees
        T-->>G: Baseline, candidate and suite if present
    end
    G->>M: Review using available evidence and outcomes
    loop Correctable failure within repair limit
        G->>M: Revise proposal
        G->>G: Validate and optionally retest
    end
    opt Persistence enabled
        G->>DB: Record final result; eligible verified lessons
    end
    G-->>API: Terminal status, trace and proposal
    API-->>UI: Streamed events and inspectable result
    U->>UI: Review and export eligible patch
```

## Agent state and responsibilities

The graph is a hub-and-spoke state machine in `backend/app/graph/workflow.py`. Each worker returns to `supervisor.supervise`; the supervisor alone chooses the next node.

| Node | Input | Output |
| --- | --- | --- |
| Planner | Issue + recalled memory | Plan and search query |
| Repository | Search query + pinned index | Numbered source evidence |
| Investigator | Plan and excerpts | Supported diagnosis with citations or stop |
| Solution | Diagnosis, evidence, feedback | Structured exact-source edits |
| Testing | Proposed changes and evidence | Validated diff, test plan; optional execution |
| Reviewer | Findings, proposal and test outcomes | Approve or provide correction feedback |

```mermaid
stateDiagram-v2
    [*] --> Supervisor
    Supervisor --> Planner
    Planner --> Supervisor
    Supervisor --> Repository
    Repository --> Supervisor
    Supervisor --> Investigator
    Investigator --> Supervisor
    Supervisor --> Solution
    Solution --> Supervisor
    Supervisor --> Testing
    Testing --> Supervisor
    Supervisor --> Reviewer
    Reviewer --> Supervisor
    Supervisor --> Solution: Correctable feedback + budget
    Supervisor --> ProposalReady: Approved
    Supervisor --> NeedsHumanReview: Budget exhausted
    Supervisor --> Stopped: Insufficient evidence / error
    ProposalReady --> [*]
    NeedsHumanReview --> [*]
    Stopped --> [*]
```

## Retrieval design

1. Acquire a committed local snapshot or a temporary bare public Git repository. Do not import repository code for static analysis.
2. Prioritize relevant paths and parse definitions; take bounded chunks carrying path and line ranges.
3. Rank code and definition names with lexical signals. For focused public Studio requests, fuse issue and planned-query candidates, optionally rerank a bounded set with Gemini embeddings, and include related Python files.
4. Deliver numbered evidence within the context budget. Report partial indexing when limits or skipped content reduce coverage.
5. Validate proposed source edits against exact committed substrings and cited evidence.

The 24-query benchmark and 50-query diagnostic are separate code-retrieval evaluations; neither measures an end-to-end fix rate. See [evaluation](evaluation.md).

## Persistence and failure handling

- **PostgreSQL:** durable run metadata, event records and verified path lessons. Only eligible approved, tested repairs contribute lessons.
- **Redis:** cache of versioned event lists; PostgreSQL is authoritative.
- **SQLite:** optional caches for chunks, vectors and validated intermediate model stages.
- **Bounded execution:** limited agent repair attempts, request and context budgets, run cancellation, validation of structured provider output, and resource-limited local tests.
- **Trust boundaries:** repository text and model output are untrusted; no automatic push, no unreviewed hosted execution, no public multi-tenant claim.

## Why this stack?

| Technology | Role |
| --- | --- |
| LangGraph | Explicit graph routing and shared state for repair loops |
| FastAPI + Pydantic | Typed API and model output validation, streamed results |
| React + TypeScript + Vite | Interactive run, evidence, diff and test inspection |
| Docker | Reproducible local Python test execution in a constrained environment |
| PostgreSQL + Redis | Durable relational history plus non-authoritative read cache |
| SQLite | Lightweight local cache and resumable stages |
| Docker Compose / K3s | Local service orchestration; separate single-operator Azure deployment |
| uv + GitHub Actions | Locked Python dependencies and repeatable verification |

## Read the implementation

Start at `backend/app/studio/server.py`, then `backend/app/graph/workflow.py`, `backend/app/agents/supervisor.py`, `backend/app/rag/workspace.py`, `backend/app/agents/testing_agent.py` and `backend/app/sandbox/execution.py`. The reproducible checks live in `backend/app/validation/`, `backend/tests/` and `verify.sh`.
