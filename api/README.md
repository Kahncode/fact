# fact.api

The FastAPI app: the factory's database, its routes and its change stream. The package also holds the foreman (`python
-m fact.api.foreman`, always on) and the scheduler the API's events call.

This file says how to run and test the package and which rules a change follows. How it works is in the pages at the
end.

## Run

```bash
uv run python -m fact.api                               # the API alone; it migrates its database at start
uv run python -m fact.api.foreman                       # the foreman, until stopped
uv run python -m fact.api.foreman --once --max-seconds 60  # one pass of it over each project, then exit
uv run fact dev                                         # the whole factory
```

Starting an API migrates the database of its `data_dir`. Never start one on the running factory's: use a data folder of
its own (`FACT_DATA_DIR=<copy>`).

## Test

```bash
uv run pytest api/tests
uv run pytest api/tests/test_auth.py::<test name>
```

Read the [testing guide](../docs/guides/testing.md) before writing a test. Shared fixtures are in `tests/conftest.py`,
with helpers beside it.

A test declares its projects with `declare_home` (`tests/project_homes.py`) before the `app` fixture starts: each is
registered as a row, and the fake GitHub serves its `.fact/` from the folder given. A test that changes a file between
two reads calls `forget_configs` or `forget_workflows`, since the API caches what it read.

Tests read a stream event by event with `tests/sse_stream.py`, since httpx's ASGI transport buffers whole responses.
Analytics tests use the `posthog` fixture (`tests/analytics_stub.py`), which refuses an event outside the catalog.

## Add or change a route

1. Declare exactly one class (`USER`, `RUNNER`, `SERVICE`, `POOL`, `WEBHOOK`, `PRESIGNED`, `PUBLIC`) and one policy, on
   the route or its router. Include the router with `auth.mount`.
2. Put each name a person or a tracker chooses under a fixed word. A path level holds fixed words or one parameter,
   never both (`tests/test_route_paths.py`).
3. Declare what a chat's agent may do on a write route with `chat_act(level, wording)`, beside the policy: its level and
   fact's words for it ([the levels](../docs/as-built/chat-access.md#what-a-chats-agent-may-do)). Without it the agent
   asks its person each time.
4. List the route with the tests that cover it (`tests/test_routes.py` and its `route_tests_*.py`).
5. Add its row to the route matrix (below).
6. Regenerate both snapshots: `uv run python scripts/route_policies_snapshot.py` and `uv run python
   scripts/openapi_snapshot.py`.
7. When the UI calls it, regenerate its client (`pnpm gen:api` in `web/`).

Only `fact.api.app` and other route modules import `fact.api.routers` (`lint-imports` refuses the rest): what other code
needs of a route goes in a module outside `routers/`.

### Route policy snapshot

`route-policies.json` lists each route's method, path, class and policy, and a write route's level for a chat (`chat`).
`tests/test_auth.py` fails when the app differs from it, so a loosened policy is a reviewed diff.

The route matrix has a table of its own, `tests/route_matrix_table.py`, its rules in `tests/route_matrix_oracle.py`.
Write a route's row from its policy, never from the snapshot.

### Auth

- A `read` policy goes only on a GET or HEAD.
- A `user` route that names a project, run, task, gate, step or artifact declares `project(...)`: `write` or `admin`
  unless it is a GET.
- Whoever may not read a project gets 404, never 403.
- `access.can` alone decides access. Access checks read rows, never GitHub.
- Every `user` route that writes calls `audit.record` in its own body, or is in `UNRECORDED` (`tests/test_audit.py`)
  with why not.
- A route that takes a run token or a pool token checks the run or the pool itself (`fact.api.auth.scope`).
- An API token's rights are applied centrally (`guard.check`, `api_tokens.narrow`), never in a route. A route that makes
  a token declares `session` (`account()`, `project(..., session=True)`), which refuses every API token.

### Public projects

- A route admits a visitor only with `project(read, ..., anonymous=True)`. Mark only what a public project's pages read.
- No anonymous read makes fact call GitHub on each request, and none writes a row.

### The published API

A published API never changes. Regenerate `openapi.json` for an addition; remove or change a path, a parameter, a field
or its schema only when the task asks for it.

A change after which the API refuses an older generation's worker adds 1 to `API_COMPAT`
(`core/src/fact/core/api_compat.py`).

## Rules for a change

### Data

- A new text or JSON column goes in `scrubbed_columns.SCRUBBED`, or in `exempt_columns.EXEMPT` with its reason.
- Every write to runs, steps, notifications, projects or mirrored tasks publishes a change hint through the session
  class. A task's is sent only for a column in `task_hints.SHOWN`: add there one that a task list or a task's page
  starts to show. A write to any other table that changes what a page shows hints its run with `events.changed`, since
  the UI does not poll for it. A bulk `UPDATE` bypasses that, so it names its rows with `events.changed`. One that
  resolves or changes notifications also calls `push_checks.check_now` with their projects, so people's devices follow.
- A process other than the API that writes those rows builds its sessions on an `events.Forwarder`.
- A route that inserts a row and returns the first one when its unique key is taken flushes the insert inside the `try`,
  before any other query: a query flushes the row too, and raises the `IntegrityError` outside it. What only a new row
  causes comes after that flush. A savepoint publishes change hints before the commit ([how hints are
  made](../docs/as-built/artifacts-and-streams.md#how-hints-are-made)).
- Starting a run or a chat, `save_output` and `write_through` may roll back inside. A caller that reads a row it loaded
  before refreshes it after the call, or takes the value it needs before. Its own rollback goes through
  [`roll_back`](../core/README.md#models).
- Read which projects exist through `fact.api.projects`, and a project's `.fact/` from its home on GitHub, never from a
  folder on the API's machine.
- A route finds its run or project, or answers its 404, with `fact.api.lookups` (`run_or_404`, `project_or_404`,
  `project_id_or_404`, `ref_or_404`).
- The PRs of a stored output are read with `fact.core.change_set_data.change_set_prs`, never from its `data`: a runner
  may have stored anything there.
- An open run is `fact.core.enums.OPEN_RUN_STATUSES`. Which of a task's runs count is one of the two rules of
  `fact.api.counted_runs`: a run stopped before it started counts for the scheduler, not for a chat.
- A new table that holds a project, its runs, its pools' keys or its tasks' keys, with or without a foreign key, is
  added to `project_delete.delete_rows`.
- A mirror row is deleted only through `mirror.store.delete` or `store.remove`. Nothing sets `runs.task_id` to NULL.
- fact closes or reopens a mirrored task's row with `row.close(reason, now)` or `row.reopen()`, never field by field: a
  list of closed tasks orders and filters by `closed_at`, which must move with the state. An issue read from GitHub
  brings GitHub's own three values (`mirror_writes.save`).
- A write to a mirrored task's state, labels or links ends with `mirror.derived.refresh` before the commit, given its
  key and, when its links change or it is deleted, the keys it named (`mirror.links.references`); issues read from
  GitHub go through `mirror_writes.save.save_issues`, which does it. Nothing recomputes the mirror later, so a write
  without it leaves other tasks waiting ([task mirror](../docs/as-built/task-mirror.md#what-is-computed)).
- A route that writes a person's action on an issue ends with `fact.api.write_through.write_through`, given the labels
  and the close reason it wrote: when the read back from GitHub fails, the row takes them ([hydrating one
  task](../docs/as-built/task-mirror.md#hydrating-one-task)).
- What learns that an issue may have changed puts its key on the to-read list (`mirror.to_read.add`) in the transaction
  that records how it learnt it, and takes nothing else from the event or listing ([the to-read
  list](../docs/as-built/task-mirror.md#the-to-read-list)).
- A mirrored task's links are read with `mirror.links.load_links` before `sub_issues`, `blockers` or `depends_on` are
  used, or `parent` is set: unread, they raise.
- The worker never touches the database: it goes through a route.
- A person's text over its limit is refused, never cut.

### Credentials and payloads

- Tokens and JWTs never go in a Temporal payload or a log.
- The factory stores no usage window, Claude's or Codex's, and never reads, stores or hands out a Claude credential.
  What it stores is one pause per runner pool.
- The API never imports a project's code: it reads the syntax tree.

### Calls to GitHub

- A GitHub that refuses is a `GitHubError`, one that cannot be reached an `httpx.HTTPError`: a route handles both.
  `fact.api.github_errors.github_or_502(what)` answers either with a 502 reading `<what>: <reason>`; a status with a
  meaning of its own is caught inside it.
- A message built from an exception that may be an `httpx` error takes its text from `github_errors.reason_of`, since a
  timeout often has none.
- A call a runner makes that must not happen twice never answers 502, 503 or 504 when its outcome is unknown, because
  the worker's client sends those again ([one dispatch per
  run](../docs/as-built/github-runners.md#one-dispatch-per-run)).

### Scheduling and webhooks

- Nothing ticks: the scheduler runs when an event calls it, and the API has no timers.
- Temporal never starts a project's workflow itself. A scheduled task's firing goes through the API's start, like any
  other.
- A workflow never acts on a webhook's payload: a webhook only wakes a wait, which reads GitHub.

### Product analytics

- The catalog of [telemetry](../docs/spec/telemetry.md) is the list of events. `AnalyticsEvent` holds exactly it: a new
  event changes the catalog first.
- Capture an event with `analytics.capture` in the transaction that records its fact.
- Properties are ids, enums, counts and durations. The person is a user id, never an email. A string outside
  `analytics.TEXT_PROPERTIES` is dropped.

## How it works

- [The API](../docs/as-built/api.md): start, routes, the published contract, runs, outputs, totals, search.
- [Auth](../docs/as-built/auth.md): classes, policies, roles, public projects, sign-in, the audit log.
- [Runner credentials](../docs/as-built/runner-access.md): pool and run tokens, GitHub tokens, Temporal JWTs, GitHub
  jobs.
- [Projects](../docs/as-built/projects.md), [onboarding](../docs/as-built/onboarding.md) and [project
  problems](../docs/as-built/project-problems.md).
- [Scheduler](../docs/as-built/scheduler.md), [runner pools](../docs/as-built/runner-pools.md), [task
  holds](../docs/as-built/task-holds.md) and [run start](../docs/as-built/run-start.md).
- [Task mirror](../docs/as-built/task-mirror.md), [internal tasks](../docs/as-built/internal-tasks.md) and
  [GitHub](../docs/as-built/github.md), webhooks included.
- [Gates and notifications](../docs/as-built/gates-and-notifications.md), [interactive
  sessions](../docs/as-built/interactive-sessions.md), [prepared sessions](../docs/as-built/prepared-sessions.md) and
  [the list of chats](../docs/as-built/chat-list.md).
- [Artifacts and streams](../docs/as-built/artifacts-and-streams.md), [secrets](../docs/as-built/secrets.md) and
  [observability](../docs/as-built/observability.md).
- [Insights](../docs/as-built/insights.md), [experiments and
  benchmarks](../docs/as-built/experiments-and-benchmarks.md), [benchmarks](../docs/as-built/benchmarks.md) and
  [database](../docs/as-built/database.md).
