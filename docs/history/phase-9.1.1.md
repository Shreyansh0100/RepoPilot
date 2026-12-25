# Phase 9.1.1 · Keep repository tests unchanged

Use merge_phase911.py from the extracted release on a Phase 9.1 root with --dry-run, then repeat without --dry-run. The installer backs up changed files in a sibling folder. To undo the change, invoke the same installer on the same destination with --rollback and the printed backup path. Run bash verify_phase91.sh --live-studio to repeat the automated checks and both live evaluations. The previous Free Tier and public data requirements still apply. See phase-9.1.md.

The solution agent now receives only cited implementation snippets as editable evidence for sandbox jobs. Other agents retain the full evidence. If a proposal still contains a protected file, the testing agent rejects the whole patch before requesting a regression or starting Docker. The existing supervisor can request a corrected proposal within its repair budget. No edits are silently dropped. With no repairs left the status becomes needs_human_review. The sandbox checks file eligibility independently. Static previews are unchanged.

The sample allows one repair. Its report includes the attempt count and a list of repair stages. A successful live sample needs a failed baseline, passing candidate, passing original suite and a failed-then-passed independent acceptance check. Requests remains a static proposal. Neither job changes upstream code.
