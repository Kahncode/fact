# The API

The FastAPI app (`fact.api`): how it starts, what every route declares, how the published contract is kept, and the
routes about runs, their steps and their outputs. Who may call a route is in [Auth](auth.md).

## Start

`python -m fact.api` runs uvicorn on `settings.api.host` and `settings.api.port`. The host `::` binds one dual-stack
socket, so IPv4 clients such as Docker's published ports are accepted too.

Uvicorn's access log is off and its log lines go through structlog; the app writes one line per request itself
([observability](observability.md)).

Started by `fact dev`, the process shuts down when its stop file appears, as on Ctrl-C.

`create_app(settings)` (`api/src/fact/api/app.py`) configures logging, starts error reports and product analytics when
their keys are set, adds the middleware and mounts the routers.

Before it serves, the app, in this order:

1. applies the database migrations, in a thread, since the migration runner starts its own event loop;
2. opens the engine, the change broker, the sessions, the authenticator, the artifact store and the Temporal connection;
3. records the version it runs;
4. ensures the `default` organization and says which projects are internal
   ([project registry](projects.md#the-project-registry)).

At shutdown it sends what analytics has queued and disposes the engine.

The foreman (`python -m fact.api.foreman`), which runs the task sync, is a process of its own in the same package ([task
mirror](task-mirror.md)). The scheduler has no process: the API's events call it ([scheduler](scheduler.md)).

## The built UI

When `web/dist` holds a build, the API serves it for every path no route matches. A path that names no file gets
`index.html`, so a reload or a shared link to `/runs/<id>` opens the app there.

A path under `/api` never falls back to the UI: an unknown API path answers a JSON 404.

The build is the router's not-found handler, not a mount at `/`: a mount would shadow every route added after it and
turn an unknown `POST` into a 405.

The built files need no credential, since they hold no data.

`fact use` makes the build in a pinned checkout. In development Vite serves the UI from the source tree instead
([factory CLI](factory-cli.md)).

## The docs for agents

`GET /docs/agents/<version>/` answers the index of fact's docs for a person's own coding agent, and `GET
/docs/agents/<version>/<page>` each page, as Markdown, without a sign-in (`fact.api.routers.agent_docs`). They are files
shipped in `fact.core` ([`core/README.md`](../../core/README.md)), read from disk: a request without a credential reads
no database. They are left out of the OpenAPI schema.

`<version>` is fact's version and a digest of the pages, such as `0.28.0-3f9c1b7a2e`
(`fact.core.agent_docs.docs_version`). A page is cached for a year (`immutable`), so its address must change whenever
its text does, and production gets new commits every hour without fact's version moving. A digest and not the commit,
because a prompt a person copied keeps working through a deploy that changed no page.

A factory keeps no other version's pages. fact's version alone redirects to the current address, and any other version
answers a 404 that names it. Neither is cached.

## Routes

Every API route is under `/api/v1`. Outside it are only `GET /health`, [`GET
/health/factory`](observability.md#the-factorys-health), the docs for agents and the local sign-in's `GET /auth/local`.

Paths are namespaced: a level holds fixed words or one parameter, never both. Why: [URLs are namespaced, never
reserved](../adr/2026-11-30-urls-are-namespaced-never-reserved.md).

Every route declares one class and one policy, and a router is included only through `auth.mount`, which refuses one
that does not ([Auth](auth.md)).

The app has no FastAPI `/docs` page and no `/openapi.json` route: every route declares who may call it, and the schema
is the committed `api/openapi.json`.

Two routers exist only in a development environment: the scheduler's on/off switch and the local sign-in.

A list that pages takes `limit` and `offset`.

## The published API

`api/openapi.json` is the committed OpenAPI snapshot, written sorted with LF endings by `scripts/openapi_snapshot.py`.

`api/tests/test_openapi_compat.py` compares the live schema with it. A removed or changed path, method, parameter,
field, field schema or `required` entry is breaking, and so is a field that becomes required. An addition fails too,
until the snapshot is regenerated.

An addition fails so that every change of the API shows as a diff of the snapshot in review. A field that becomes
required is breaking because it refuses every client that does not send it.

The comparison is `fact.core.schema_diff`, which the SDK's API snapshot uses as well.

A project's settings are returned as plain JSON, not as the config's schema, so a change to `.fact/project.yaml` does
not break the published API.

Answers give a run's and a step's statuses, outcomes, trigger and executor, and an output's type, as the enums of
`fact.core.enums`, so the web's maps over them fail the type check when a value is missing. The columns stay plain
strings: a stored value outside its enum makes the answer fail, so removing a value of one of these enums has to
consider the rows that hold it: a migration renames it there, or the answer reads it as a current one.
`fact.api.stored_outcomes` does so for a step's `rate_limited`, stored until 2 December 2026, which reads as
`failed_error`.

Two fields stay plain strings, since no enum holds all their values:

- an output's `state`: each output type has its own words, and a project's script records any. A pull request's `state`,
  read from it, is a `ChangeSetState`, or null when the text is none;
- an inbox item's `notification_type`: an older row may hold a type fact no longer has. What a task or run needs
  (`needs`) is a `NotificationType`, and skips such a row.

## The runs list

`GET /runs` lists the runs of the viewer's own projects. `GET /projects/{project}/runs` lists one project's, with the
same filters and rows.

Active runs (any status but `finished`) come first, then the newest. `sort=cost` or `sort=duration` puts the largest
first instead.

A page holds 50 runs by default and at most 200. The `X-Total-Count` header counts every run the filters match.

The answer is a plain list, not an envelope with a cursor, so the published route keeps its shape. Code that must see
every open run, such as an upgrade, asks for `open=true` and pages on `created_at` with `until`: an offset skips a run
when another leaves the filter between two pages.

Plain filters are `project`, `status`, `open`, `outcome`, `started_by`, `workflow_type`, `task_key`, `workflow_id`,
`since` (created at or after) and `until` (created before). The dates read `created_at`, since a queued run has no
start. `status=paused` lists the runs that read Paused, which the other open statuses leave out; `open=true` lists every
run not finished, paused ones included, and `open=false` the finished ones.

The filters Insights links to use the SQL expressions Insights counts with (`fact.api.run_predicates`), so a count and
the list behind it agree:

- `version`, which needs one `workflow_type` and a project;
- `stage` (the run reached it), with `attempts`, or `min_attempts` and `max_attempts`, there; `failed_stage`;
  `needed_person`;
- `merge` (`auto_merged` or `human_review`) and `bucket` (`auto_merged`, `human_review`, `other`, `failed`);
- `merged_since`, `merged_until` and `merged_by` (`person` or `no_person`: whether someone touched the change set,
  answered a gate, or it waited for a review before the merge);
- `ended_since` and `ended_until`, on the run's end;
- `cost_since` and `cost_until`: a finished step that has a cost or ran an agent ended in that window.

What each number counts is in [insights](insights.md).

A row adds the task's title from the mirror, the current stage of an active run, the change set's PRs, and whether its
task waits on a person (`needs_you`): an open notification of the task or of the run asks something
(`fact.api.task_needs.needing_you`, one query for the page). The current stage is the latest step not finished, else the
latest step, labelled from the manifest.

A PR in a row carries its change set's state and, once merged, whether a review was needed. A PR's own state is not
stored.

## One run

`GET /runs/{id}` returns the run with its steps (ordered by queued time, start, stage and attempt), its outputs, its PRs
and what it needs from a person.

Its `manifest` is the workflow's stages as recorded at the run's start, null before it starts. `GET /runs/{id}/moves`
gives the moves between stages that any run of the same workflow version made
([insights](insights.md#edge-shares-and-moves)).

Its `task_url` is the issue's page, null for an internal task. Its `handoff_note` is the text of the
[note](run-lifecycle.md#handoff-note) the run left, null until it leaves one. No list of runs has it.

Its `temporal_url` is empty unless `temporal.ui_url` is set and the viewer is a factory admin: only they pass the access
check in front of Temporal's UI.

Why a run waits and which instructions are queued come from the workflow itself, through `GET /runs/{id}/status` ([gates
and notifications](gates-and-notifications.md)).

`POST /runs` starts a run ([run start](run-start.md)). `POST /run-records` only writes a run row, for tests and the
seeded API; it takes the service credential.

## Recording a run

A run's worker writes its records through `runner` routes. An unknown run or step is 404; a second run row with the same
`workflow_id` is 409.

`POST /runs/{id}/steps` creates a step: `running` when the body has a start, else `queued`.

Creating a step is idempotent. The same run, stage and attempt posted again returns the existing row with 200, restarted
with its outcome and end cleared. Why: an activity retried after its worker died takes the row over and finishes it.

`PATCH /steps/{id}` refuses (422) a `log_ref`, `transcript_ref` or `changes_ref` outside `runs/<the step's run>/`: a run
never points at another run's file.

`PATCH /runs/{id}` that finishes the run also ends its steps still `running` as `failed_error`, gives its slot back and
resolves the notifications it makes moot. The pool's next start follows the response.

In a PATCH body, an explicit `null` is ignored for a column that cannot be null. Only nullable ones (outcome, times,
references, a step's cost, turns, peak context and outputs) can be cleared.

## Outputs

`PUT /runs/{id}/outputs/{key}` creates or replaces what the run produced under `key`: an output type such as
`change_set` or `proposal`, a state, a URL and its data. Replacing makes the activity that records it safe to retry.

A `change_set` whose PRs name a repository that is none of the project's (its home and its
[confirmed](projects.md#a-repository-is-confirmed-once) ones) is refused, 403: a run gets no token to open a PR there.

`GET /runs/{id}` gives them with the run, oldest first.

Scores about a run have routes of their own ([experiments and benchmarks](experiments-and-benchmarks.md)).

## Totals

A run's totals are recomputed from its finished steps on every step PATCH: machine time, human wait time, tokens (in,
out, cache read, cache write) and cost.

A step's machine time is its wall time minus the human wait inside it.

The recompute is one `UPDATE` of subqueries, made after the writer locked the run's row (`SELECT ... FOR UPDATE`).
Without the lock, two writers finishing steps of one run at once could each store a sum that misses the other's step on
Postgres.

A step's cost is null when it is unknown: neither reported by its harness or its script nor estimated. The run's cost
sums the known ones, and `cost_unknown_steps` counts the steps that ran a model without one. Why: [a cost no harness
reports is estimated](../adr/2026-12-27-a-cost-no-harness-reports-is-estimated-from-a-price-table.md).

## Search

`GET /search` finds projects, tasks and runs for the command box. How tasks match and rank is in [task
lists](task-lists.md#search).

A run matches by the start of its id, or by its task's key, issue number or title. Runs come newest first.

The ranking is plain `LIKE` and `CASE`, which SQLite and Postgres both run, so there is no search engine to keep.
Matching is by words and prefixes: a typo finds nothing.
