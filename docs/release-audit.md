# Release audit

## What is ready to demonstrate

The local Python workflow connects pinned source, bounded tool use, extracted citations and a human decision about a patch. The best demo includes a rejected change. The public showcase uses a scripted fixture. Hosted Studio is restricted to an operator. It does not expose the local investigator or sandbox.

## Findings and decisions

- The CLI, graph and workspace previously checked the same list of prose modes separately. They now share a single capability definition in `backend/app/rag/modes.py`. The ranking order and v10 default remain unchanged. Earlier modes still support paired experiments and compatibility tests.
- The old release procedure repeated storage, API and sandbox tests in four configurations. Run `bash scripts/check_retrieval.sh quick` for the focused suite. The release procedure runs the full suite once on v10 and checks routing and workflows on v15, v18 and v19. Use the older matrix only when intentionally retesting a historical release.
- An aggregate threshold can hide ranking regressions. The release comparison checks each frozen question, target, route and rank against the published report, excluding machine-dependent timing. Investigate changes before updating the reference data.
- The investigator can miss code beyond the index budget. Check the partial flag. A valid citation establishes source provenance. It cannot certify a diagnosis. The 32 author-written prompts are regression fixtures. An independent evaluation still needs fresh questions and external reviewers.
- Do not treat scripted repairs as a live success rate. Multi-user isolation, sustained load, provider availability and broad repair accuracy remain unverified. The single-node rollout has downtime. Verify signed-out access, operator login, history and logout before sharing the public URL.

## Reproduce

Use Python 3.12 with the committed lock file. From the repository root run the focused and release checks above. For integration tests with Docker, run `bash verify.sh`. See the [evaluation protocol](evaluation-21.md) and [hosting checklist](release-22.md).
