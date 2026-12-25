# Release checklist

- [ ] Select a license if open-source reuse is intended.
- [ ] Run locked backend tests and Ruff; build the frontend.
- [ ] Run `bash verify_phase10.sh` and `bash deploy/build.sh`.
- [ ] Record the 50-query report with commit IDs and recall; do not tune on the holdout.
- [ ] Record separate live Gemini outcomes, latency and request counts if enabled.
- [ ] Inspect staged files and full Git history for secrets before publishing.
- [ ] Capture a demo video or screenshots without credentials or session URLs.
- [ ] On staging, verify real OAuth, TLS, logout, restart, database backup and restore.
- [ ] Test oversized repositories, cancellation and storage exhaustion.
- [ ] Keep owner-only access; do not advertise public multi-tenant service.
