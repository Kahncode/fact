---
name: testing
description: The rules for which tests to write and how. Use before writing, changing or deleting a test, and when reviewing a change's tests.
scope: project
---

# Testing

A test is code we pay for on every run, every refactor and every review. It earns its place by catching a mistake that a reviewer reading the diff would plausibly miss, and that would otherwise reach users or later code. Write the fewest tests that pin the behavior; when in doubt, leave it out.

## What earns a test

1. **Spec rules**: behavior `docs/spec/` or the task states as a rule (the failure cap counts back to the latest manual run; an unknown cost is NULL, never 0).
2. **Published contracts**: the API and its OpenAPI snapshot, Temporal handler names and payloads, the database schema and migrations, task-source write-backs, CLI exit codes and machine-readable (`--json`) output.
3. **The golden path of each feature, once**, through its public entry point: the route, activity, workflow or command a caller uses.
4. **Edge cases of logic that branches**: empty, boundary, limit reached, malformed input, each error path the code handles on purpose.
5. **Regressions**: a bug that shipped gets a test that fails without the fix.
6. **Safety invariants**: secrets kept out of logs, argv and payloads; path traversal refused; workspace isolation; workflow determinism under replay.

An acceptance criterion gets a test only when it falls in this list. Otherwise its evidence is a `file:line` or a command and its output: "Sync labels creates the four `priority:*` labels" is covered by the golden-path test of the labels sync route and `labels.py:<line>`, not by a test that the list holds four labels.

## What a reviewer checks by reading

These cost more to keep than they catch; the diff shows them:

- Constants, defaults, literal mappings and config values, ours or shipped (`fact.yaml`, `.fact/*`). Committed config gets one test that every file validates, never a test of its values.
- Constructing a Pydantic model, dataclass or enum; field names; getters; one-line glue.
- What a framework already guarantees: Pydantic validation, FastAPI 422s, SQLAlchemy, Typer parsing, httpx, Temporal itself.
- Wording of prompts, messages, comments and CLI tables. Assert the key values a reader relies on (the id, URL, cost, status). Text that is itself the product (PR body, handoff note) gets one golden test per renderer.
- Private helpers already exercised through the public path.
- Exact call order and exact mock arguments. Assert outcomes and the invariants the spec states ("`learn` runs before `mark_done`"), never the full sequence of calls.
- Log lines, unless the log is the behavior (a token is never logged).

## Shape

- **Wide over many**: wiring, routing and glue are tested through their entry point, in the golden-path test. A unit with real logic (parsing, ordering, state machines, limit counting, time math) gets its own focused tests.
- **One place per behavior**: a behavior shared by many callers (unknown run → non-retryable, API down → exit 1, a best-effort step failing leaves the run going) is tested once where it is implemented. Variants of one behavior are one `pytest.mark.parametrize` table, not near-copies.
- **Real over mocked**: real SQLite with migrations, real git repos, Temporal's time-skipping environment, `httpx.MockTransport` fakes that keep state. A mock stands in for what is slow or outside (GitHub, Claude), and the assertion checks what our code did with the fake's answer, never the answer echoed back.
- **Assert what matters**: as many assertions as the behavior needs, often one. Each assertion is one a wrong implementation would fail.
- **Adjust before adding**: when a change alters behavior, update or delete the tests that pinned the old behavior before writing new ones. A test that no longer earns its place by the list above is deleted.

## Independent

**Hard rule.** Every test passes when run alone, in any order and in parallel with any other test. pytest, Vitest and Playwright are all covered.

- A test never reads state that another test writes. Shared setup (a seeded API, a template database, a Temporal server) is either read-only or reset to its seed for each test, and a test that writes works on data it created itself.
- Order is never a fix. No `dependencies` between Playwright projects to sequence scenarios, no file naming to order them, no "runs last".
- Work out what a test asserts from the setup it owns, never from counts or lists another test can change.
- A test that passes only after another test has run, or fails only beside one, is broken: fix its isolation, never its position.
- Tests run in random order (`pytest-randomly`); a failure prints its seed, and `--randomly-seed=<seed>` reproduces it.

## Deterministic

A test gives the same answer on every run, on every OS, under load:

- Time is controlled: Temporal's time-skipping environment, an injected clock, or an `asyncio.Event` or future the test sets. Real `sleep` and polling loops cost wall time on every CI run; wait on the event that marks the condition instead.
- Concurrency is forced: a test of an interleaving drives it with events or barriers, so it holds whatever the scheduler does. A race the test cannot force is reviewed, not tested.
- Each wait that could hang (a subprocess, a workflow result, a queue) has its own short timeout, so a hang fails fast with its cause; pytest-timeout's 60 s is the last resort.
- Network is localhost fakes only, on port 0 (the OS picks a free port). Paths come from `tmp_path`.
- Inputs are fixed: no `now()`, random values or dict-order luck in assertions.
- A Temporal environment starts through `testing/temporal_server.py` (`start_time_skipping`, `start_local`), never `WorkflowEnvironment` directly: it uses the servers fact's sandbox image ships, so a test never downloads one.
- A scan (`fact.core.secrets`) uses the betterleaks fact's sandbox image installs, or the one in `.tools/` (CI and `scripts/setup.py` install it there, or a developer once: `uv run python -I core/src/fact/core/betterleaks.py .tools`); the root `conftest.py` never lets a test download it.
- A fixture that betterleaks would flag (it scans fact's repository in pre-commit and CI) is obviously fake text or built at runtime (`"ghp_" + "..."`). Never an inline allow comment (pre-commit and CI pass `--ignore-gitleaks-allow`) and never an entry in `.github/betterleaks.toml`, which is for known non-secrets outside tests.
- A test on a shared Temporal server reads time from the server (`await env.get_current_time()`); earlier tests have skipped its clock ahead.
- A worker test that starts Temporal workers on the shared server starts them inside `temporal_env.holding_workers()`, as `standard_harness.workers` does. A test that pytest-timeout fails never leaves its `async with`. The autouse fixture `_no_abandoned_workers` (`worker/tests/conftest.py`) cancels its task, so its workers shut down, and replaces the server. The timed-out test then fails alone, and the next test can still register its workers on the same task queue.
- Logging is put back after every test: the root `conftest.py`'s autouse fixture `_restore_logging` restores the root logger's handlers and level, the quiet libraries' levels and structlog's config, and clears structlog's context variables. Without it the DEBUG console handler that `configure_logging` adds (through `create_app` or a worker role) stays for the next test in the same xdist process, and a Temporal workflow's log line with a traceback can outlast the workflow's 2 s deadlock limit. A test never restores logging itself.
- A Temporal server's workflow listing (`list_workflows`) reads its visibility store, which the server writes asynchronously after a start with no event to wait for: a listing right after a start misses it. A test of code that lists workflows answers that listing from the workflows it started, read by `describe` (consistent at once), as `api/tests/test_orphan_workflows.py` does.
- A test that fails once without a code change is flaky: fix its cause, making it deterministic by the rules above. Never delete, skip, mark xfail, loosen its assertions or raise its timeout to make it pass, and never rerun until green: a test goes only when the behaviour it pins is gone (Adjust before adding), never because it is red.

## Paths

fact runs on Windows, macOS and Linux, and agents test on Linux alone: most Windows-only failures are a path's text form (a quoted, escaped or joined path whose backslashes or drive letter the code and the test spell differently). So:

- Every `tmp_path` already holds a space and a non-ASCII character (the root `conftest.py` puts pytest's temp folders under `fact tmp é`): a path a test or the code quotes, escapes or joins by hand breaks on Linux too.
- Expected text comes from the code's own formatter: build a quoted, escaped or joined path with the function the code uses (`_systemd_quote`, `shlex.join`, `subprocess.list2cmdline`, `Path.as_posix()`), or parse the output and compare the paths it reads back. Never write the quoting by hand (`f'"{path}"'`).
- Paths are compared as paths, `Path(a) == Path(b)`, never by string equality or `startswith` on `str(path)`.
- A path's length is the other Windows-only failure: Git for Windows opens no path over 260 characters unless `core.longpaths` is on, so the factory runs git through `fact.worker.host_git.run_git`, which turns it on. A test of a deep checkout pads its folder past 260 characters (`test_loads_from_a_data_dir_whose_pinned_clone_s_own_files_pass_windows_path_limit` in `worker/tests/test_loader.py`).
- Code that writes a path into a format for another platform (a unit file, a plist, a Scheduled Task, a command line) is tested with a `PureWindowsPath` and a `PurePosixPath` holding a space, read back from what it wrote (`cli/tests/test_runner_service.py`), so the Linux run checks the Windows spelling.

## Processes, files and ports

On Windows a process ends asynchronously and what it held is released later: an exited process stays listed while any handle to it is open, and its pid is soon reused; a file open in any process cannot be deleted or moved (WinError 32); a listening socket can outlive the connection that ended. Agents test on Linux, where an assertion made too early passes by luck; on Windows it fails one run in ten. Every Windows flake on `main` so far was one of these. So:

- A process's liveness is `fact.core.process_records.process_alive(proc)`, in code and tests; never `is_running()`, `pid_exists()`, a zombie status or `os.kill(pid, 0)`, which `scripts/process_liveness.py` refuses in CI's `lint`. A process is a `psutil.Process` taken while it ran (its pid and create time), never a bare pid read again later.
- Gone is waited for, never sampled: after a kill, terminate or stop, wait for the end with a short timeout (`Popen.wait(timeout=...)`, `asyncio.wait_for(proc.wait(), ...)`, `psutil.wait_procs`) before asserting it ended or touching what it held. When the code under test ends something, the code waits for the end itself, so the test asserts at once; a test that needs its own wait or retry there has found a product bug a Windows runner will hit: fix the code.
- A test that starts a process ends it, waits for it and closes its pipes before the test ends (`with subprocess.Popen(...)`, `communicate(timeout=...)`, or a fixture's `finally`).
- A file is opened with `with` and closed before anything may delete, move or rewrite it; a generator or stream reading a file opens, reads and closes it per chunk rather than holding it across an `await` or `yield` (as `presigned.file_chunks`). A folder holding git objects (read-only on Windows) is removed through `make_writable_and_retry`.
- A port is closed once its owner has closed its listener and ended: assert on the owner (its record gone, its process waited for), never by connecting to the port (`harness/tests/test_claude_code_live.py`).

## Fast

The suite runs on every check loop and every CI push. Guidelines, not limits:

- A unit test runs well under 100 ms. One over about 1 s is a golden path, a regression or a safety test, and earns its time.
- Expensive setup (a Temporal environment, a template git repo, a migrated database) is built once per module and copied or reset per test, so tests stay independent (above). A Temporal test server is shared per module, never per run.
- The SQLite database at head is built once per run, not once per xdist worker: the root `conftest.py`'s session fixture `sqlite_at_head` migrates it under a file lock while the other workers wait, and each test copies it (the API's `sqlite_template`, the worker's `migrated_db`). Every worker migrating its own at once outlasted the 60 s test timeout on CI's 2-CPU Windows runner. A test that starts the API on a new SQLite file needs no copy of its own: the root autouse fixture `_new_sqlite_starts_at_head` makes `migrate.upgrade` to head copy that database first, so the start's upgrade finds nothing to do (from an empty file it outlasted the timeout too).
- A test of a real timeout or kill uses the shortest duration that still proves it.
