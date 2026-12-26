# RepoPilot

**A debugging assistant for Python developers who can point to a suspected bug.** Give RepoPilot a public GitHub repository, a file, a function or line range, and the behavior you expect. It inspects the code, checks whether the location fits the issue, and proposes a patch and a regression test for review.

[Watch the demo](docs/portfolio/media/studio-demo.gif) · [Open the scripted walkthrough](https://repopilot.indonesiacentral.cloudapp.azure.com/showcase) · [Run locally](#quick-start) · [See the evidence](#evaluation) · [CI](https://github.com/Shreyansh0100/RepoPilot/actions)

<!-- PORTFOLIO_MEDIA_START -->
![RepoPilot Studio showing the agent workflow, a proposed diff and regression results](docs/portfolio/media/studio-overview.png)

*Studio running a scripted local example. The [screenshots and demo guide](docs/portfolio/demo.md) are available even when the Azure VM is offline.*
<!-- PORTFOLIO_MEDIA_END -->

## One repair, end to end

A session stays valid at the exact instant it should expire. In **Targeted Python repair**, select the function responsible for expiration and describe the boundary condition. Here is the change from one live exercise.

```diff
 def active(now, expiry):
-    return now <= expiry
+    return now < expiry
```

An independently written test checked the session before, at and after expiry. It failed on the original and passed on the proposed version in Docker.

1. **Check the location.** RepoPilot pins a Git commit, resolves the selection with Python’s syntax tree and retrieves related code within a bounded search. A model must support its location decision with a quote from the supplied source.
2. **Keep the developer in control.** If another location looks more likely, Studio shows the evidence and asks for confirmation. A changed revision stops that retry. When the evidence is insufficient, the workflow can stop without a patch.
3. **Constrain the edit.** Python checks that each replacement matches unique text inside the selected excerpt and that the resulting file parses. The developer decides whether to apply the diff.
4. **Distinguish proposals from executed fixes.** Hosted Studio displays proposals. Supported local exercises can run regression tests against both versions in Docker. A passing test covers only the behavior it checks.

[Targeted repair guide](docs/targeted-repair.md) · [Verification rules](docs/verification.md) · [Example of a rejected patch](docs/agent-recovery.md)

## Quick start

For the scripted demo, install Git, Python 3.12, [uv](https://docs.astral.sh/uv/) and Node.js 22.12+ with npm. No model key is required.

```bash
git clone https://github.com/Shreyansh0100/RepoPilot.git
cd RepoPilot
REPOPILOT_ALLOW_PAID=0 bash start_studio.sh
```

Open the private loopback URL printed by the launcher. Keep its session key private. Docker with Compose is required for the full local integration setup.

| Mode | What to expect |
| --- | --- |
| [Public walkthrough](https://repopilot.indonesiacentral.cloudapp.azure.com/showcase) | A fixed example that illustrates the workflow. |
| [Local Gemini session](docs/targeted-repair.md) | Choose GitHub and Gemini, enable targeted repair, then enter a Python path, selection and issue. Public excerpts go to Google with your consent. Check billing and quota before use. |
| [Hosted Studio](https://repopilot.indonesiacentral.cloudapp.azure.com/) | Single-operator GitHub sign-in. A configured Gemini session can analyze public code. Docker and local repository access stay disabled. |

For local integration checks, run `bash verify.sh`. The [release checklist](docs/release-checklist.md) covers broader checks and operating requirements.

## Evaluation

| Check | Observed result | What it measures |
| --- | --- | --- |
| Local automated suite | 475 passed, zero skipped | Software behavior and integration, including storage and sandbox checks |
| Live Gemini repairs | 3 of 5 attempted exercises passed independent tests. Two stopped with HTTP 503 before a patch. Five more were unattempted. | Small synthetic functions with the location supplied |
| [Scripted workflows](docs/agent-recovery.md) | 8 accepted, 2 deliberately incomplete fixes sent for review | Control flow and rejection behavior with supplied proposals |
| [Source lookup](docs/evaluation-21.md) | 20/32 definitions in the top five with the definition index, compared with 14/32 using lexical fallback | Retrieval on four pinned packages, separate from repair quality |

The live sample is too small to estimate general repair accuracy. A valid quote can still support a mistaken diagnosis. Related code may lie outside the search budget, and human review remains necessary.

**Why ask for a location?** In an earlier 18-question trial on packaging, redis-py and Pydantic, adding GrepAI over MCP left top-five hits at 4/18 on both search paths. Asking developers to identify a suspect function makes the editable scope explicit while keeping automated search available for cross-checks. [Retrieval tradeoffs](docs/grepai.md) · [Recorded lookup results](docs/portfolio/phase21-results.json)

## System architecture

React and TypeScript stream progress from FastAPI. A LangGraph supervisor routes shared state between six specialist agents. Targeted repair allows up to two repair retries. PostgreSQL stores run history, Redis caches events, and SQLite supports local caches.

```mermaid
flowchart TD
    UI[Studio] --> API[FastAPI]
    API --> G[LangGraph supervisor]
    G --> P[Planner and repository agents]
    P --> I[Investigator]
    I -->|Supported location| S[Solution agent]
    I -->|Different location or uncertainty| H[Human review]
    S --> T[Testing agent]
    T -->|Supported local runs| D[Docker sandbox]
    T --> R[Reviewer]
    D --> R
    R -->|Revision requested within budget| S
    R -->|Proposal or stop reason| H
```

The diagram shows the logical sequence. Workers return to the supervisor between steps. The Azure deployment uses K3s, GitHub OAuth and HTTPS. The local sandbox is intended for reviewed code.

[Architecture notes](docs/portfolio/system-design.md) · [Operations](docs/operations.md) · [Hosting](deploy/README.md) · [Optional investigator](docs/investigation.md) · [Development history](docs/history/README.md)

## Source map

| Directory | Responsibility |
| --- | --- |
| `backend/app/agents` and `backend/app/graph` | Planning, routing, review and retries |
| `backend/app/repository`, `backend/app/investigation` and `backend/app/rag` | Git snapshots, location checks and retrieval |
| `backend/app/sandbox` and `backend/app/validation` | Local execution and evaluation |
| `backend/app/studio` and `frontend/src` | Streaming API and review interface |
| `backend/tests` | Automated checks |

## License

No open-source license has been selected. Third-party components retain their respective licenses.
