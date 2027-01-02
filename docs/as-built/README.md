# fact as built

What runs, how the parts talk, what each package is for and where each part is described. Everything under
`docs/as-built/` states what the code does; what it should become is in [`docs/spec/`](../spec/README.md).

fact turns tracker issues into reviewed GitHub pull requests with coding agents. Temporal runs every workflow durably,
the API owns the data and starts the work, and runners give it compute.

## System Overview

```mermaid
flowchart LR
    UI["Web UI"]
    GH["GitHub: issues, PRs, checks"]
    subgraph control["Control plane"]
        API["API, start_next inside"]
        FM["Foreman"]
        T["Temporal server"]
        DB[("Factory database")]
        ART[("Artifact store")]
    end
    subgraph machine["A runner's machine"]
        R["Runner"]
        SB["Run workspace or sandbox: clones, commands, agent"]
    end

    UI -->|"HTTP, SSE"| API
    GH -->|webhooks| API
    API -->|"tasks, checks, App tokens"| GH
    API --> DB
    API --> ART
    API -->|"start, signal, query"| T
    FM -->|"reads tasks and PRs"| GH
    FM --> DB
    FM -->|"change hints"| API
    R -->|"polls its projects' tasks"| T
    R -->|"reports, asks for tokens and URLs"| API
    R -->|"presigned uploads"| ART
    R -->|"push, PRs, comments"| GH
    R --> SB
```

## What runs where

| Process | Started as | What it does |
| --- | --- | --- |
| API | `python -m fact.api` | Serves the UI and `/api/v1`, owns the database, mints GitHub and Temporal credentials, runs `start_next` ([scheduler](scheduler.md)) and takes webhooks. It migrates the database at start. |
| Foreman | `python -m fact.api.foreman` | The always-on service: a time-boxed pass over each project, on its own time, a new one's at once. A pass runs the task sync (its tracker and pull requests), closes and restarts its open runs, and starts the next ones ([task mirror](task-mirror.md)). Every 5 seconds it also looks whether a device is due a notification, which the API then sends ([On a device](gates-and-notifications.md#on-a-device)). |
| Runner | `python -m fact.worker --role runner` | Hosts its pools' projects: their workflows, fact's built-in ones, the fires of their scheduled tasks, their control activities and every workspace activity ([runners](runners.md)). |
| Temporal server | dev server locally, fact's own build hosted | Keeps workflow state and task queues ([runner credentials](runner-access.md)). |

A project's code runs only on its runners, and fact has no Temporal worker of its own. Why: [Project code never runs in
the factory](../adr/2026-12-04-project-code-never-runs-in-the-factory.md).

The worker process and the agent are separate: a runner starts commands and agent sessions in the run's workspace, and
the runner itself never runs there. Why: [The worker never runs where the agent
runs](../adr/2026-11-28-the-worker-never-runs-where-the-agent-runs.md).

Locally, `fact dev` starts all of it on one machine ([Local Process Model](#local-process-model)).

Hosted, the control plane is Railway services: `api`, `foreman` (the always-on service), `temporal` with its Postgres,
`temporal-ui`, `cloudflared` and `deploy-cron`, which starts the hourly deploy. The factory database and the artifact
store are Supabase's, and runners are on people's machines or in GitHub Actions jobs. Setup is in
[deploy](../guides/deploy.md). Why: [Cloud on Railway and
Supabase](../adr/2026-11-27-cloud-on-railway-and-supabase-with-self-hosted-temporal.md).

Locally the factory database is the SQLite file `fact.db` and the artifact store a folder; hosted they are Postgres and
an S3 bucket. Both choices are one setting each ([configuration](configuration.md)).

### How a run goes through them

1. A person (`POST /api/v1/runs`) or `start_next` starts a run: the API writes its row, builds its input and starts the
   workflow in the project's Temporal namespace ([run start](run-start.md)).
2. A runner of the project's pools picks the workflow up, prepares the workspace and runs the steps ([run
   lifecycle](run-lifecycle.md), [workflows](workflows.md)).
3. Each step reports to the API when it starts and ends, and sends its log and transcript to the artifact store while it
   runs ([artifacts and streams](artifacts-and-streams.md)).
4. A step that needs a person opens a gate; the answer goes through the API to the waiting workflow ([gates and
   notifications](gates-and-notifications.md)).
5. The run pushes its branch and opens, checks and merges its change set ([pushes](pushes.md), [change
   sets](change-sets.md)).

Temporal history is for the engine: the UI reads rows and artifacts, and nothing about a step is stored in the database
beyond its `steps` row.

## Component Map

| Component | Path | Responsibility |
| --- | --- | --- |
| `fact.core` | `core/` | The shared foundation: settings, database models and migrations, the types and contracts that cross processes, task sources, GitHub access, artifacts, secrets. |
| `fact.api` | `api/` | The FastAPI app, the scheduler, the task mirror and its sync, sign-in and access, Insights. |
| `fact.sdk` | `sdk/` | What a project's workflow code imports: workflows, stages, steps, harness values, the `.fact/` checker, and the Markdown check. |
| `fact.worker` | `worker/` | The runner and the GitHub runners job: loading project versions and running activities. |
| `fact.harness` | `harness/` | `fact-harness`, run in the sandbox: one agent session with Claude Code, Codex or Pi. |
| `fact.cli` | `cli/` | The `fact` command: runs and operates the factory's machine and the runners, nothing else. |
| Web UI | `web/` | The React app; the API serves its build. |
| Site | `site/` | The public website `sofact.dev`; see `site/README.md`. |
| fact's project config | `.fact/` | fact's own workflows, prompts, hooks, schedules, scorers and sandbox, and the stock base projects extend. |
| Built-in workflows | `builtin/.fact/` | The analysis of an experiment or a comparison, served by each project's runner as the project's own runs ([built-in workflows](builtin-workflows.md)). |
| Factory settings | `fact.yaml`, `fact.local.yaml`, `fact.production.yaml` | The defaults, one machine's own (git-ignored) and the hosted factory's overlay. |
| Scripts | `scripts/` | Development, snapshot, seeding and deploy scripts, all Python. |
| Test helpers | `testing/`, `conftest.py` | Shards, the shared test Temporal server and stand-ins every package's tests share. |
| Images and deployment | `docker/`, `deploy/`, `.railway/` | The images, fact's Temporal server and the Railway project as code. |
| Brand sources | `brand/` | The avatar, the share image and the pencil masks' sources. |
| Agent tooling | `.claude/` | The settings enabling the `kahnclaude` plugin. |
| tare | [Kahncode/tare](https://github.com/Kahncode/tare) | External: the codebase metrics dashboard. fact only runs its GitHub Action once a day, at tare's `main`, and nothing imports it. The monthly `code_health_report` scheduled task reads its records from the branch `tare-data`. |

## Package Dependencies

The packages share the `fact.*` namespace and one uv workspace. Dependencies point inward, to `fact-core`.

```mermaid
graph TD
    api["fact-api"] --> core["fact-core"]
    cli["fact-cli"] --> core
    sdk["fact-sdk"] --> core
    worker["fact-worker"] --> sdk
    worker --> core
    harness["fact-harness"] --> core
```

The boundaries are import-linter contracts in `[tool.importlinter]` of `pyproject.toml`; `uv run lint-imports --no-cache
pyproject.toml importlinter-cycles.toml` checks them and the loop rule below in pre-commit, CI and `scripts/check.py
lint`:

| Contract | What it refuses |
| --- | --- |
| Dependencies point inward | `fact.core` importing anything above it, `fact.sdk` importing the API, the CLI or the worker, and any import between those three. |
| Clients call workflow handlers by name | `fact.api` or `fact.cli` importing `fact.sdk`: they signal, update and query by the names in `fact.core.gates`. |
| The harnesses depend only on `fact.core` | `fact.harness` importing the SDK, the worker, the API or the CLI, since it runs in the sandbox. |
| Nothing of the factory imports the harnesses | Harness code running in a factory process. |
| Only the app imports the API's routes | Any module outside `fact.api.routers` but `fact.api.app` importing a route module, for types too: what a route shares with other code lives outside the routes. |
| The task sync never reaches what starts a run | `fact.api.sync` importing `fact.api.foreman`, `fact.api.scheduler` or `fact.api.start_task`, directly or through others, for types too: starting a run [uses the sync](task-mirror.md#the-foreman). |

Why: agents write most of the code, so a broken boundary has to fail pre-commit and CI rather than wait for a reviewer
to notice it.

Inside `fact.core`, `fact.api`, `fact.cli`, `fact.worker`, `fact.sdk` and `fact.harness`, no two sibling modules import
each other, directly or through others, at any depth: an `acyclic_siblings` contract in `importlinter-cycles.toml`, with
no ignored import. An import inside a function counts; one under `TYPE_CHECKING` does not, as it never runs. It has a
file of its own because `exclude_type_checking_imports` holds for a whole file, and the boundaries above count type-only
imports. Both files run with `--no-cache`: grimp's cache shares file times between the two graphs but not their imports,
so the second would read stale ones and miss a new loop.

In `fact.api` the direction is [the design's](../spec/overview.md#code-depends-one-way). The mirror is two packages for
it: `fact.api.mirror_writes` saves a task's change and sends or resolves its notifications, notifications read
`fact.api.mirror`, and that one uses neither. What several parts write stands on its own: `fact.api.push_checks`, since
every session writes those rows, and `fact.api.webhook_deliveries`, since the sync prunes what the webhooks store.

Fix a violation rather than loosen a contract. An exception goes in `ignore_imports` with a follow-up issue.

A project's `.fact/` is loaded by path, outside any package import-linter sees, so `python -m fact.sdk.check` checks its
imports ([workflows](workflows.md)).

`worker/tests/test_in_process_state.py` guards another boundary: it fails when `worker/src` or `sdk/src` keeps an
`asyncio` lock, event or semaphore in a module, class or instance attribute, or an empty mutable container at module
level, because a run must survive a restart. Its `ALLOWED` list says for each exception why losing it costs only speed.

## Clients while the API restarts

Every worker and CLI call to the API retries while the API is away, so an upgrade that restarts it changes nothing
anyone sees (`fact.core.http_retry`).

| Client | Budget since the first attempt | Retried on |
| --- | --- | --- |
| Worker (`fact.worker.client.api_http`) | 60 s | Connection errors, and 502, 503 and 504 for any method |
| CLI (`fact.cli.api_client.make_client`) | 5 s, then "Is `fact dev` running?" | Connection errors for any method, and 502, 503 and 504 for idempotent methods only |

The wait starts at 0.25 s and doubles up to 5 s.

A connection error is safe to resend whatever the method, because the request never reached the API. A 502 or 503 is
not: the API also answers one after doing work (`POST /runs` records a failed start when Temporal refuses), so the CLI
never resends a `POST`. The worker's calls are reports, safe to send twice, but for the dispatch of a GitHub job: the
API answers 500 when its outcome is unknown, so it is not sent again ([one dispatch per
run](github-runners.md#one-dispatch-per-run)).

A status is retried only for a body that can be sent again. A streamed upload is not, so `StepReporter` sends it again
with a fresh stream, for the same 60 s.

## Local Process Model

`uv run fact dev` starts and supervises a Temporal dev server, the API and a runner, the foreman with a pass over each
project every 10 minutes, and beside them the UI's Vite dev server. Temporal's UI is on port 8233 and fact's on 5173.
The commands are in [factory CLI](factory-cli.md).

The supervised processes run detached and outlive `fact dev`: each has a record in `run/`, and the next `fact dev`
adopts the ones still alive. Restarting `fact dev` therefore touches no running work.

`uv run fact dev --pinned` runs the API and the runner from the pinned checkouts under `pinned/factory/` instead of the
source tree, one runner per version still holding runs ([upgrades](upgrades.md)). Agents editing fact then never edit
the factory that runs them.

A record is a process only while its pid is alive with the start time recorded, so a reused pid is never taken for it.
`fact.core.process_records.process_alive` is the one liveness check.

On Windows that check waits on the process's own handle. An exited process stays listed while any handle to it is open,
so psutil's `is_running()` and `pid_exists()`, and its `wait`, report a dead process as alive.

## The data folder

`data_dir` holds everything a machine's factory or runner writes: `~/.fact` from a checkout, `/data` in the hosted
images, and the runner home for an installed runner. An entry exists only where the process that writes it runs.

| Entry | What it holds |
| --- | --- |
| `fact.db`, `temporal.db` | The factory database and the Temporal dev server's, on SQLite. |
| `artifacts/` | The local artifact store. |
| `step-logs/<run>/` | The raw step logs a runner kept. |
| `workspaces/` | Run workspaces and chat session folders, and the lock files of shared Docker volumes. |
| `repos/` | Clones: the repository cache (`cache/`) and bases (`bases/`). |
| `pinned/` | Pinned versions: `factory/<sha>/`, `projects/<project>/<sha>/`, and `current`. |
| `versions/` | The versions an installed runner runs, one environment each. |
| `run/` | Process records, logs and stop files, worker generations, slots, the runners' last heartbeats, the sandbox images' background builds (`sandbox-builds/`), and an upgrade in progress. |
| `tools/` | The betterleaks binary, where no image provides it. |
| `github-job/` | The log of a GitHub runners job. |
| `local-token` | The local service credential, which the foreman and the CLI send to the API. |
| `github-app-later` | Set when a person left the GitHub App for later: `fact dev` asks again only with `--configure`. |
| `fact-dev.lock`, `fact-dev.pin` | The lock allowing one `fact dev` per data folder, which names its source tree, and the pin that one runs from. |

`fact cleanup` removes the files of old versions and ended runs; `fact reset` empties the folder ([factory
CLI](factory-cli.md)).

## Index

### The foundation

- [Configuration](configuration.md): factory settings, project config and the files it is made of.
- [Database](database.md): the engine, every table, key fields, migrations.
- [Observability](observability.md): logs, request ids, error reports, monitors, product analytics.
- [Artifacts and streams](artifacts-and-streams.md): the store, presigned URLs, live output, server push.
- [Secrets](secrets.md): finding and scrubbing them, and the check before a push.
- [GitHub](github.md): the App, tokens, the client, labels, checks, webhooks.

### The API

- [API](api.md): app start, route conventions, runs, steps and outputs, the published snapshot.
- [Auth](auth.md): route classes and policies, sign-in, access to projects, public projects, the audit log.
- [A chat's access to fact](chat-access.md): a chat's token, what its agent asks its person first, the requests and
  their answers.
- [Runner credentials](runner-access.md): pool tokens, run tokens, Temporal namespaces and JWTs, GitHub's OIDC.
- [Projects](projects.md): the registry, pause and delete, visibility, setup checks.
- [Onboarding](onboarding.md): from New project to an active project.
- [Project problems](project-problems.md): what keeps a project from running, and refusals.
- [Insights](insights.md): what each number counts.

### Tasks and scheduling

- [Task sources](task-sources.md): reading tasks from GitHub Issues and writing back.
- [Task mirror](task-mirror.md): the cached tasks, hydration, the to-read list, the foreman's passes, the task sync and
  its daily comparison, lost runs.
- [Internal tasks](internal-tasks.md): scheduled tasks and the ones fact creates.
- [Task lists](task-lists.md): the Tasks page's pages, groups and counts, in SQL, one task's page, and search.
- [Scheduler](scheduler.md): `start_next`, its triggers, slots and the preview.
- [Task holds](task-holds.md): why a ready task does not start, and what releases it.

### Runs

- [Run start](run-start.md): `POST /runs`, the `route` hook, the run's input.
- [Run lifecycle](run-lifecycle.md): outcomes, outputs, stop, the handoff note, long waits, follow-ups.
- [Workflows](workflows.md): stages, step types, the activity contract, the checker.
- [Agent sessions](agent-sessions.md): an agent step from prompt to result.
- [Harnesses](harnesses.md): the harness protocol and live sessions.
- [Harness adapters](harness-adapters.md): Claude Code, Codex and Pi.
- [Gates and notifications](gates-and-notifications.md): answering a run, and what reaches the Inbox.
- [Interactive sessions](interactive-sessions.md): conversations with an agent, and drafts.
- [Prepared sessions and turn timings](prepared-sessions.md): a chat made ready before its first message, and how long
  each turn's phases take.
- [The list of chats](chat-list.md): what counts as a chat, its state, count and unread mark.
- [Chats that change `.fact/`](fact-chats.md): AI edit, going on with an open PR, and the commit that only opens one.
- [Chat history](chat-history.md): the chats that ended, and their search.
- [Planning](planning.md): planning runs, proposals and landing a plan.
- [Chats on a gate and on results](gate-and-results-chats.md): their tasks, first context, endings and end.
- [Pushes](pushes.md): checkpoints, pushing, path limits.
- [Change sets](change-sets.md): describing, opening, classifying and merging pull requests.
- [CI and review](ci-and-review.md): waiting for checks and for people.
- [Standard workflow](standard-workflow.md): fact's own workflow for a task, step by step.
- [Experiments and benchmarks](experiments-and-benchmarks.md): variants, dry runs and scorers.
- [Benchmarks](benchmarks.md): benchmark tasks, their points and fills, and comparisons.

### Workers and runners

- [Workers](workers.md): the two roles, queues, heartbeats, stopping.
- [Workflow versions](workflow-versions.md): loading and pinning a project's `.fact/`.
- [Runner pools](runner-pools.md): caps, live capacity, pauses and the halt.
- [Runners](runners.md): the runner process, slots, workspaces.
- [Sandboxes](sandboxes.md): the Docker runner, images and isolation.
- [GitHub runners](github-runners.md): a run in a GitHub Actions job.

### Operating it

- [Factory CLI](factory-cli.md): `fact dev`, the supervisor, cleanup, the runner service.
- [Setting up a runner](runner-setup.md): the runner home, `join`, `configure`, `leave`, `status`, and `--dev`.
- [Upgrades](upgrades.md): generations, following a ref, the hosted upgrade.

### The UI and the rest

- [Web app](web-app.md): stack, routing, live updates, chats saved on the device, session, tests.
- [Web pages](web-pages.md): what each page shows and reads.
- [The web app's chats](web-chats.md): the Chats pages, a chat over the page and a chat's page.
- [A run's page](web-run-page.md): its graph, steps and step output.
- [Seeded data](seeded-data.md): the seeded API, for reviewing and testing the UI.
- [Built-in workflows](builtin-workflows.md): `analyze`, the project's own runs on its runner.
