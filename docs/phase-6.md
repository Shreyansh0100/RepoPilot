# Phase 6 — Python execution sandbox

## Merge on macOS

From the extracted archive, use the helper to add Phase 6 to a Phase 5 project. A separate installation can use this archive's backend directly.

```sh
python3 merge_phase6.py ~/Documents/Repo_Pilot --dry-run
python3 merge_phase6.py ~/Documents/Repo_Pilot
cd ~/Documents/Repo_Pilot/backend
uv sync --locked
uv run pytest -q
uv run ruff check .
```

The helper compares modified destinations with the Phase 5 release before writing. Conflicts stop the preflight. Review the reported file manually if this happens. The printed backup directory beside your project contains the original files under their relative paths and changes.txt. To roll back, restore those files and remove only the newly added files in the list after checking for subsequent work. Existing dependencies and local settings stay in place.

## Verify with Docker

Start Docker Desktop with a trusted local Linux engine. From backend, build the image once and after any image changes. Building downloads the base image and pytest dependencies. No API key is required for this check.

```sh
docker info >/dev/null
docker build -t repopilot-sandbox:6 ./sandbox_image
REPOPILOT_DOCKER_TEST=1 uv run pytest -q tests/test_sandbox.py::test_real_docker
uv run python -m app.graph.cli --demo --sandbox
```

The demo uses scripted model replies and real pytest invocations. Look for a testing rejection on attempt one, then proposal_ready with two attempts, tests_executed true, baseline failed and candidate passed. The baseline failure demonstrates the original defect. The demo has no existing test files, so no suite field appears. Omit --sandbox to preserve Phase 5 preview mode.

## Follow one repair

1. app/graph/cli.py injects DockerRunner only for --sandbox. app/graph/workflow.py passes it to the testing agent. app/graph/state.py records execution statuses and retains the first regression that fails on the baseline.
2. app/agents/testing_agent.py builds the diff and replacement contents together from validated Phase 5 edits. Nothing is applied to the working tree. app/agents/solution_agent.py clears stale results between attempts.
3. app/sandbox/execution.py selects committed Python files from the Phase 3 index. It runs the regression first on the original, then on the patched copy. Conventional test_*.py or *_test.py files trigger an additional candidate suite run. Each stage uses a new container. Failures return a bounded excerpt through the existing supervisor loop. app/agents/reviewer.py receives the outcome after checks pass.
4. app/sandbox/docker.py transports JSON via stdin. sandbox_image/worker.py constructs a temporary tree in the container and invokes pytest. A passing stage requires a passing test call and exit code zero. A failed test call on the original counts as reproduction. Setup, collection or empty-test errors are insufficient. A failure can still have an unrelated cause, so inspect the test and diagnosis.
5. tests/test_sandbox.py covers the lifecycle, static limits, mocked Docker outcomes and fixed trusted examples for the worker. The real Docker integration test is opt-in. For an exercise, run the demo with --max-repairs 0 and inspect repair_history. Exit code 2 indicates no approved solution.

## Real usage and boundaries

```sh
uv run python -m app.graph.cli --local /path/to/committed/python/project --live --sandbox "Describe the failing function and expected behavior"
```

Use only reviewed projects and a trusted image. Live calls incur model costs. The model can receive code, generated tests and up to 1,800 trailing characters of untrusted failure output per failed stage. Logs may contain sensitive content. Do not include secrets. The default Docker context receives eligible committed Python files. Uncommitted changes are ignored.

This release targets small Python projects using the standard library and pytest, with imports from the repository root or src. It excludes non-Python data, repository configuration, symlinks and files filtered by Phase 3. It rejects hidden Python paths, truncated indexes, more than 500 Python files or more than 2 MB of Python source. Proposals may edit existing Python source only. It does not install repository dependencies. Complex projects such as RepoPilot itself need a separately reviewed dependency image and may need additional fixtures. The ordinary RepoPilot developer tests run via uv.

The runner specifies a non-root user, no network, no bind mounts, no added credentials, a read-only root, dropped capabilities, no new privileges, 64 MiB temporary storage, one CPU, 256 MiB memory and 64 processes. Each invocation has a 30 second deadline and 64 KiB combined output limit. The runner requests automatic removal and attempts forced removal on interruption. Check docker ps -a for leftover repopilot- containers after daemon or host failures. Containers and pytest output do not provide proof against malicious code. Keep this local and avoid hostile repositories. Do not run the worker directly on unknown inputs.

SANDBOX_UNAVAILABLE means check the Docker CLI, engine and image tag. SANDBOX_TIMEOUT, SANDBOX_OUTPUT_LIMIT and SANDBOX_RESOURCE_LIMIT stop orchestration. A test_error may indicate missing dependencies or collection failures. A passing baseline means the regression failed to demonstrate the bug. tests_executed only indicates a completed test call during the current attempt. Check status and execution together.
