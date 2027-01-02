# Testing fact

fact's own testing rules. They add to the general ones, and win where they differ: `/kahnclaude:testing` in a person's
session, `.fact/prompts/shared/testing.md` in a run's prompts (the same text).

## What counts here

- **Spec rules** are what `docs/spec/` or the task states: the failure cap counts back to the latest manual run; an
  unknown cost is NULL, never 0.
- **Published contracts** are the API and its OpenAPI snapshot, Temporal handler names and payloads, the database schema
  and migrations, task-source write-backs, CLI exit codes and machine-readable (`--json`) output.
- **Entry points** are the route, activity, workflow or command a caller uses.
- **Safety invariants** include secrets kept out of logs, argv and payloads, workspace isolation, and workflow
  determinism under replay.
- **Read, not tested**: the values of `fact.yaml` and `.fact/*`, what Pydantic, FastAPI (422s), SQLAlchemy, Typer, httpx
  and Temporal guarantee, and the wording of prompts. Text that is the product (a PR body, a handoff note) gets one
  golden test per renderer.
- **Behavior shared by many callers** (an unknown run is non-retryable, an API that is down exits 1, a failed
  best-effort step leaves the run going) is tested once, where it is implemented; variants are one
  `pytest.mark.parametrize` table.
- **Real over mocked** means real SQLite with migrations, real git repositories, Temporal's time-skipping environment
  and `httpx.MockTransport` fakes that keep state. Only what is slow or outside (GitHub, Claude) is faked.
- A new page in `web/` joins `PAGES` (`web/e2e/pages.ts`): `themes.spec.ts` renders each in both themes, and
  `widths.spec.ts` checks that it holds at 390 and 768 px. A public page also joins that check's signed-out list.

## Independent

pytest, Vitest and Playwright are all covered.

- No `dependencies` between Playwright projects to sequence scenarios.
- A harness test has a Claude Code config dir of its own (`harness/tests/conftest.py`): a resume looks for its session
  in the whole dir, so in the machine's, which a run's sandbox sets, a test found what another had saved.
- Tests run in random order (`pytest-randomly`); a failure prints its seed, and `--randomly-seed=<seed>` reproduces it.

## Deterministic

- Time is Temporal's time-skipping environment, an injected clock, or an `asyncio.Event` or future the test sets.
  pytest-timeout's 60 s is the last resort, never the wait itself.
- A wait for something to appear is not a speed limit. `web/`'s limits, Testing Library's `asyncUtilTimeout` (`findBy`,
  `waitFor`), Vitest's `expect.poll.timeout` and its `testTimeout`, Playwright's `expect.timeout` and `timeout`, are set
  once for the whole suite, far above what the slowest first render takes on a loaded machine, so they only catch a test
  that hangs; a passing test never waits for them. Never set one per test, never use `vi.waitFor` or `vi.waitUntil`
  (their 1 s cannot be set for the suite; ESLint refuses them), and never raise them to get a flaky test through: a page
  that shows the wrong thing, misses an update or loses a click is a bug to fix. Why: a page's first render in a test
  file takes 0.7 to 0.9 s on an idle machine, so Testing Library's default of 1 s measured the machine's load. A
  scenario's first page after a reset takes 4 to 5 s when every Playwright worker loads one at once, so Playwright's
  default of 5 s did too.
- A Temporal environment starts through `testing/temporal_server.py` (`start_time_skipping`, `start_local`), never
  `WorkflowEnvironment` directly: it uses the servers fact's sandbox image ships, and gives them 45 s to start, as
  temporalio's 5 s is too short when the other test processes hold CI's 2 CPUs.
- A test starts at most one local Temporal dev server (`start_local`, or one the code under test starts, as `fact
  cleanup` does), plus at most one more in a fixture its file shares (`scope="module"`), whose start counts against the
  file's first test, in each xdist worker that runs one of them.
- A dev server stays in memory. One on a file (`--db-filename`) syncs each of its commits to the disk: about 110 for its
  start and 410 once versioned workers and a run have used it, which took 30 to 57 s on CI's Windows runner, against
  about 5 s in memory. Only `cli/tests/test_cleanup_temporal.py` needs a file; it builds it with the syncs off
  (`--sqlite-pragma`) and runs no worker on it. What Temporal answers about versions and runs is tested in memory
  (`cli/tests/test_drainage.py`).
- On Windows pytest-timeout ends the whole test process and no teardown runs, so the root `conftest.py` puts each test
  process in a job object (`fact.cli.job_object`): the system kills everything it started, a Temporal server included.
  It first names the stuck test and prints every thread's stack to the log: an xdist worker's stdout goes nowhere, so
  `testing/stuck_tests.py` sends the report to its stderr. Never write a watcher process for this: it looks processes up
  while they end, which is a race. Elsewhere a timeout fails the test alone and its teardown runs.
- The sandbox image ships both servers because a download at test time failed sound code: the network and the
  container's clock stay out of a test's setup. Elsewhere both are installed ahead in `~/.fact/tools/`, the same pinned
  versions, by `scripts/install_tools.py` through the shared downloader (`fact.core.release_download`: retried, each
  checked by its SHA-256).
- A time-skipping test (`start_time_skipping`) uses the image's Java test server, else the pinned one in
  `~/.fact/tools/` (CI and `scripts/setup.py` install it, or a developer once: `uv run --no-project python -I
  scripts/install_tools.py`); without either it fails at once saying so, and never lets temporalio download one.
- The two server versions follow `temporalio`'s defaults. `core/src/fact/core/temporal_cli.py` and
  `testing/temporal_test_server.py` pin them, and `.fact/sandboxes/python/Dockerfile` repeats them
  (`testing/test_temporal_server.py` checks they match). On Dependabot's pull requests
  `.github/workflows/temporal-tools.yaml` updates them; when you bump `temporalio` yourself, run `uv run --no-project
  python -I scripts/update_temporal_tools.py`.
- A test that needs Temporal's dev server (Worker Deployment Versioning, Schedules) calls `start_local` and never skips:
  the pinned CLI is installed ahead in `~/.fact/tools/` (CI and `scripts/setup.py` do it, or a developer once: `uv run
  --no-project python -I scripts/install_tools.py`), else the `temporal` on PATH is used, and without either the test
  fails saying so. The time-skipping server cannot do it: it implements no `CreateSchedule`.
- A workflow test answers a gate from inside the fake `record_gate_opened` activity (`gate_decisions` in
  `worker/tests/standard_fakes.py`). With only a gate open and no timer or activity pending, the time-skipping server
  jumps straight to the workflow's timeout, so an answer sent after the gate opened loses the race. A test that answers
  by itself polls the `status` query for the open gate and answers before it awaits the result.
- A scan (`fact.core.secrets`) uses the betterleaks fact's sandbox image installs, or the one in `~/.fact/tools/` (CI
  and `scripts/setup.py` install it there, or a developer once: `uv run --no-project python -I
  scripts/install_tools.py`); `testing/scans.py` never lets a test download it.
- A test scans with the real betterleaks only when marked `@pytest.mark.real_betterleaks` (or its file's `pytestmark`);
  elsewhere `testing/scans.py` has the scan find nothing, and only the held secrets are scrubbed. Mark a test whose
  result depends on what betterleaks finds, and no other: every text the app stores is a scan, a process each time,
  which took a third of the API tests' CPU.
- A fixture that betterleaks would flag (it scans fact's repository in pre-commit and CI) is obviously fake text or
  built at runtime (`"ghp_" + "..."`). Never an inline allow comment (pre-commit and CI pass `--no-allow-signatures`)
  and never an entry in `.github/betterleaks.toml`, which is for known non-secrets outside tests.
- A test on a shared Temporal server reads time from the server (`await env.get_current_time()`); earlier tests have
  skipped its clock ahead.
- The time-skipping server's clock never bounds a wait from above: once a run ends nothing holds it, and it may skip to
  the timeout of an activity long completed (an agent step's is 65 minutes) before the test reads it. That a run did not
  wait is asserted from its history, which then holds no `TIMER_STARTED` event
  (`test_a_refused_session_resumes_at_once_on_another_pool_that_takes_the_run`).
- A test that replays its run at each workflow task (`workers(..., cached=False)`) runs a small workflow of
  `worker/tests/standard_variants.py` (`OnlyWaits`, `OnlyImplements`, `OnlyReviewed`), never the whole `Standard`,
  unless it stops early in it: the cost grows with the square of the steps.
- A worker test that starts Temporal workers on the shared server starts them inside `temporal_env.holding_workers()`,
  as `standard_harness.workers` does. A test that pytest-timeout fails never leaves its `async with`. The autouse
  fixture `_no_abandoned_workers` (`worker/tests/conftest.py`) cancels its task, so its workers shut down, and replaces
  the server. The timed-out test then fails alone, and the next test can still register its workers on the same task
  queue.
- Logging is put back after every test: the root `conftest.py`'s autouse fixture `_restore_logging` restores the root
  logger's handlers and level, the quiet libraries' levels and structlog's config, and clears structlog's context
  variables. Without it the DEBUG console handler that `configure_logging` adds (through `create_app` or a worker role)
  stays for the next test in the same xdist process, and a Temporal workflow's log line with a traceback can outlast the
  workflow's 2 s deadlock limit. A test never restores logging itself.
- A Temporal server's workflow listing (`list_workflows`) reads its visibility store, which the server writes
  asynchronously after a start with no event to wait for: a listing right after a start misses it. A test of code that
  lists workflows answers that listing from the workflows it started, read by `describe` (consistent at once), as
  `api/tests/test_orphan_workflows.py` does.

## Paths

fact runs on Windows, macOS and Linux, and agents test on Linux alone.

- Every `tmp_path` already holds a space and a non-ASCII character (the root `conftest.py` puts pytest's temp folders
  under `fact tmp é`): a path a test or the code quotes, escapes or joins by hand breaks on Linux too.
- The formatters expected text is built with are the code's own: `_systemd_quote`, `shlex.join`,
  `subprocess.list2cmdline`, `Path.as_posix()`.
- A path's length is the other Windows-only failure: Git for Windows opens no path over 260 characters unless
  `core.longpaths` is on, so the factory runs git through `fact.worker.host_git.run_git`, which turns it on. A test of a
  deep checkout pads its folder past 260 characters
  (`test_loads_from_a_data_dir_whose_pinned_clone_s_own_files_pass_windows_path_limit` in
  `worker/tests/test_loader.py`).
- Code that writes a path into a format for another platform (a unit file, a plist, a Scheduled Task, a command line) is
  tested with a `PureWindowsPath` and a `PurePosixPath` holding a space, read back from what it wrote
  (`cli/tests/test_runner_service.py`), so the Linux run checks the Windows spelling.

## Processes, files and ports

Every Windows flake on `main` so far was a process, file or port taken as gone too early.

- A process's liveness is `fact.core.process_records.process_alive(proc)`, in code and tests; never `is_running()`,
  `pid_exists()`, a zombie status or `os.kill(pid, 0)`, which `scripts/process_liveness.py` refuses in CI's `lint`. A
  process is a `psutil.Process` taken while it ran (its pid and create time), never a bare pid read again later.
- Gone is waited for with `Popen.wait(timeout=...)`, `asyncio.wait_for(proc.wait(), ...)` or, for a process the test did
  not start itself (a relay, a grandchild), `_wait_gone` of `fact.core.live_sessions`, which polls `process_alive` up to
  a limit (`_wait_end` in `harness/tests/test_claude_code_live.py`). Not `psutil.wait_procs` there: on a loaded Linux
  its `pidfd_open` can fail with `EINVAL` on a process that is not the test's child and is ending. A test that starts a
  process ends it with `with subprocess.Popen(...)`, `communicate(timeout=...)` or a fixture's `finally`.
- A file is opened with `with` and closed before anything may delete, move or rewrite it; a generator or stream reading
  a file opens, reads and closes it per chunk rather than holding it across an `await` or `yield` (as
  `presigned.file_chunks`). A folder holding git objects (read-only on Windows) is removed through
  `make_writable_and_retry`.
- A port is closed once its owner has closed its listener and ended: assert on the owner (its record gone, its process
  waited for), never by connecting to the port (`harness/tests/test_claude_code_live.py`).

## Fast

- A Temporal test server is shared per module, never per run. One per test costs about 0.5 s each and dominated the
  suite; one per run stopped skipping time after tests that cancel a run mid-activity, and the next test hung.
- The SQLite database at head is built once per run, not once per xdist worker: the root `conftest.py`'s session fixture
  `sqlite_at_head` migrates it under a file lock while the other workers wait, and each test copies it (the API's
  `sqlite_template`, the worker's `migrated_db`). Every worker migrating its own at once outlasted the 60 s test timeout
  on CI's 2-CPU Windows runner. A test that starts the API on a new SQLite file needs no copy of its own: the root
  autouse fixture `_new_sqlite_starts_at_head` makes `migrate.upgrade` to head copy that database first, so the start's
  upgrade finds nothing to do (from an empty file it outlasted the timeout too).

## Playwright

How scenarios are seeded and served is in `web/e2e/` (`global-setup.ts`, `fixtures.ts`).

- Each worker has its own seeded API, put back to the seed before every scenario, so no scenario depends on another. It
  is reset in place, not restarted: the port and the browser's session stay valid.
- The UI is served built, by one `vite preview`. The dev server sends every module to each new browser context, which
  held all the workers to the pace of one.
- The number of workers is `os.availableParallelism()`: Playwright's default counts the host's cores in a container
  limited to fewer.
- Two elements' positions are compared from one `evaluate`, never from two `boundingBox()` calls: a banner with its own
  read can move the page between them.

## What runs where

- Each test runs where it is worth its time. The session that writes a change runs the tests it wrote and the existing
  ones that cover the code it touched, by file name. A run's Test step (`scripts/check.py test`) runs the changed test
  files again and a short fixed list that checks the whole codebase. CI alone runs the full suite, on every PR that
  touches Python. The Test step used to run the changed packages and all their dependents, 59% of the suite on a typical
  change: on 102 past PRs, 35 test files had failed there; the short rule runs 6% of the suite and catches 33 of them
  (its list was chosen knowing them), and CI the other two.
- A test joins `WHOLE_CODEBASE_TESTS` when a change to a file it never names can break it (a registry, a snapshot, a
  list of every route) and it takes a few seconds at most.
- CI runs each test once. There are no repeated or nightly jobs, and no test is rerun until green: a flaky test is
  prevented where it is written and fixed at its cause.
- On a run's own PR, a `fix_ci` session that finds a flaky test re-runs the failed jobs once per head commit, so the PR
  goes on, and the test is filed as a `fact:idea` at once to be fixed at its cause ([Change
  sets](../spec/change-sets.md), Fixing CI). That is the factory's, not CI's: a red `main` is never re-run.
- CI splits the suite into shards of whole test files (`pytest --shard K/N`, `testing/shard.py`), so a module's shared
  server starts in one job only. The split reads only the collected files and `testing/durations.json`, never their
  order, so every shard computes the same one whatever the seed.
- The split is a small plugin of fact's own rather than `pytest-split`: it adds no dependency, keeps files whole, and is
  the same whatever the random order.
- `test` has 2 shards, `test-windows` 4, `postgres` 3. They run 4 xdist workers on 2 CPUs (`postgres` 2), as the tests
  mostly wait on subprocesses and the disk.
- A shard that takes more than 5 minutes ends with a warning on the run's page (`testing/shard.py`) and never fails for
  it: the runners' speed varies enough to fail a shard whose tests all pass, which would turn `main` red and hold the
  deploy. The jobs' 9-minute limit is only for a stuck job, and a test stuck past 120 s gets
  every thread's stack in the log (`faulthandler_timeout`). Answer the warning by speeding up the slowest tests
  `--durations` lists, or by adding a shard.
- Each test job (`test`, `test-windows`, `postgres`) installs the pinned tools its tests use in one step before them,
  the local action `.github/actions/tools`: it restores `~/.fact/tools/` from GitHub's cache, keyed on the platform, the
  tools and the files that pin them, and `scripts/install_tools.py` downloads only what is missing, retried. An
  unchanged pin downloads no release; an unreachable cache is a download, never a failure.
- A pull request's CI only reads GitHub's cache (the tools, uv's and pnpm's packages, the Playwright browser, the Docker
  layers); `main` writes it. A PR's entries would serve no other PR, and the cache has a 10 GB limit.
- When the shards' times drift apart, refresh the table from a full run with `pytest --store-durations`. A stale table
  only unbalances them.
- A new push to a pull request cancels its CI still running. Every other run (`main`, by hand) is in a concurrency group
  of its own and is never canceled: GitHub cancels a pending run of a shared group even without `cancel-in-progress`, so
  grouping by branch could drop a queued run of `main`.
