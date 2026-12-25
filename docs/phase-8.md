# RepoPilot Studio · Phase 8

## Quick start on macOS

Keep your Phase 7 credentials and Docker volume. From the extracted release folder, run the merge commands once. They check all destinations, skip identical files and make a backup beside your checkout. The backup's changes.txt lists additions and updates. Local conflicts stop the merge before any write. To undo, restore the original workflow.py from that backup and remove only newly installed files you have not edited.

```sh
python3 merge_phase8.py ~/Documents/Repo_Pilot --dry-run
python3 merge_phase8.py ~/Documents/Repo_Pilot
cd ~/Documents/Repo_Pilot
bash verify_phase8.sh
bash start_studio.sh
```

For a standalone install, enter the extracted folder and use the last two commands. With no Phase 7 credentials you can still run the opening preview. For saved history, set up Phase 7 as described in docs/phase-7.md. With Docker available the verification script starts the existing Phase 7 services, checks the sandbox image, applies pending migrations and runs all integration tests. Without Docker it runs the offline suite.

The launcher opens a private URL on 127.0.0.1:8765. Keep Terminal running. If no tab opens, use the full link that the launcher prints. Never post that link, .env files or your API keys. Ctrl+C stops Studio and expires its key. PostgreSQL and Redis remain available. Pass --port 8766 to choose a different port. Use bash start_studio.sh again to reopen.

## Two-minute walkthrough

1. The opening scripted example uses a temporary Git commit. The session validator incorrectly accepts a session at its expiration boundary. The graph retrieves code, proposes a change, rejects the first attempt and produces a second proposal. No model calls, Docker execution or history writes occur on page load.
2. Select a workflow node for its actual invocations. The supervisor routes the six workers. In the preview the reviewer requests the repair. Durations are measured worker times. Open Changes to compare the file, Evidence for the pinned lines and Tests for the generated test plan. Split mode is available on wide desktops. Use Export to keep a JSON copy of the full response including source.
3. Choose New run, Demo, Run Python tests in Docker and Save history & recall memory. Start run. The testing agent now catches the first bad edit. The original regression should fail and the second candidate pass. Repeat to inspect recalled file paths. This example has its own memory scope.
4. Open Run history for PostgreSQL activity over the past 14 database calendar days. The chart includes saved workflows only. Select a row for the event sequence. Search filters the visible page. Memory shows up to 100 recent lessons from the Phase 7 recall window. The sidebar keeps five full runs until refresh. Saved events contain metadata only, so old diffs cannot be restored from the database.
5. Use Command+K to find a view or session run. The theme switch persists locally. Use Settings to check the active repository and storage health.

## Your own repository

Restart with a trusted committed checkout, for example bash start_studio.sh --repo "$HOME/Documents/my-python-project". The default is the RepoPilot project root. New run offers that one local checkout or a public GitHub HTTPS repository. A server setting controls the local directory. Browser clients cannot request arbitrary paths.

For real issues configure OPENAI_API_KEY and LLM_MODEL in backend/.env and restart. Live mode requires explicit consent on every submission. Paid calls may send the issue, names, excerpts and test failure output to the provider. Use only reviewed repositories you may share. Docker mode inherits the small standard-library Python and pytest limits from Phase 6. Leave it off for incompatible projects. Proposed edits stay in memory. A proposal is not a commit. Stop closes the stream but requests already submitted may still incur costs. For large changed files the visual diff falls back to a compact patch.

## Architecture and files

- backend/app/studio/__main__.py starts a loopback Uvicorn instance and generates a per-process access key. The key moves from the browser fragment into session storage. Studio is for a trusted single-user machine. Do not expose it through a tunnel or public port.
- backend/app/studio/server.py serves the Vite build and authenticated endpoints for status, timelines, memory, activity and a streamed POST. It uses the existing Postgres/Redis store. The usual app.main service remains available separately.
- backend/app/studio/demo.py provides fixed model responses and a real temporary repository. The small change to backend/app/graph/workflow.py adds an optional event callback for worker starts and outcomes. Existing CLI calls continue to work.
- frontend/src/api.ts handles authorization and streamed events. main.tsx manages navigation, session history, run submission and analytics. RunView.tsx renders the workflow, source, aligned split diffs, tests and timeline. style.css defines the responsive themes. The SVG mark, fonts and third-party license notices are packaged locally.
- backend/tests/test_studio.py covers authorization, consent, workflow streaming, repair limits and optional storage and Docker integrations.

## Rebuild the UI

The prebuilt frontend/dist is included for immediate use. Generated builds are ignored by Git. After cloning source or changing React code, use Node 22.12+ or Node 24 and npm. On a Mac with Homebrew you can install Node with brew install node.

```sh
cd frontend
npm ci
npm run build
cd ..
bash start_studio.sh
```

The integrated launcher is the full application. Vite alone does not host the Python endpoints. While developing, run npm run build -- --watch in frontend and refresh the Studio tab after changes. Assets are served locally. No hosted UI account is needed.
