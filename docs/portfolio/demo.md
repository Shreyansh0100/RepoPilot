# RepoPilot | Demo and portfolio capture

## 60-second walkthrough

| Time | Show | Narration |
| --- | --- | --- |
| 00–10s | Studio run inspector | "RepoPilot investigates one issue on an immutable Git snapshot. This run uses scripted responses, so the demonstration needs no model account." |
| 10–20s | Six specialist agents and repair loop | "A LangGraph supervisor orchestrates planning, repository retrieval, diagnosis, solution, testing and review." |
| 20–30s | Evidence tab | "The diagnosis and edits refer to real source evidence with file and line ranges." |
| 30–42s | Changes tab | "The candidate changes the expiration boundary while preserving the rest of the validator." |
| 42–52s | Tests tab with local Docker run | "The regression fails on the baseline and passes on the repaired candidate. Static preview mode only shows a test plan." |
| 52–60s | Agent activity / review | "The trace shows the bounded repair, the final verdict and why a human must review a proposal before applying it." |

## Generate real screenshots and a GIF

Start Docker Desktop and run `bash verify.sh` if local dependencies, frontend build or the sandbox image are missing. The examples are from the actual Studio, not a rendered mockup.

Install-free for the project dependency lock: the optional capture helper uses an isolated uv environment with Playwright and Pillow. Installing these tools may require internet access. It starts an isolated loopback Studio, enables no live model, selects the built-in demo, disables persistence and records only the browser viewport (never terminal output or the private URL).

```bash
uv run --no-project --with playwright --with pillow python scripts/capture_portfolio.py --docker
```

If Chrome is not installed, download the Playwright Chromium browser first:

```bash
uv run --no-project --with playwright python -m playwright install chromium
```

Use the same capture command without `--docker` for a static preview. It will label the GIF and screenshots as a scripted preview with no test execution. The helper adds the generated media links in the README only after verifying the UI completed its run. The GIF is a sequence of real captures rather than a continuous screen recording.

Expected files:

- `docs/portfolio/media/studio-overview.png` — workflow, candidate diff and run summary.
- `docs/portfolio/media/studio-evidence.png` — cited source excerpts.
- `docs/portfolio/media/studio-tests.png` — generated regression and actual status or explicit preview.
- `docs/portfolio/media/studio-activity.png` — chronological agent steps.
- `docs/portfolio/media/studio-demo.gif` — the four views in sequence.

Review every capture before committing. Do not publish private issue text, code, repository identifiers, credentials, browser address-bar fragments, session links, raw usage details with secrets, or private history.

## Existing deployment check (owner only)

1. Open the configured HTTPS domain in a signed-out window. Confirm unauthenticated access is redirected/rejected, rather than exposing Studio APIs.
2. Sign in with the authorized GitHub account and run the scripted demo. Verify evidence, changes and review render. Hosted tests are static by design.
3. Sign out and confirm authenticated endpoints are no longer accessible. If deploying a new version, confirm the expected image/revision and service health on the host. A GitHub push alone does not prove redeployment.
4. On GitHub, open Actions → RepoPilot release checks → the run for the cleanup commit and confirm all jobs completed successfully. The hosted image workflow is manual; confirm it only when it was actually dispatched.

Never enable public multi-user access just to make a recruiter demo possible. Use the screenshots, GIF and local scripted workflow instead. Keep archived cleanup backups until the CI and hosted checks are complete.

## Interview preparation

See the existing [five-minute interview guide](../demo-and-interview.md), [system design](system-design.md) and [evaluation card](evaluation.md). Be ready to explain why a baseline failure is required, how evidence constrains edits, why a supervisor is useful, and why the benchmark is not a live issue-fix rate.
