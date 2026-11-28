# fact

---

## Project overview

fact is a software factory: a service that turns tracker issues into reviewed GitHub PRs using coding agents, with Temporal running every workflow durably.

- Works on any git + GitHub project, including projects that span several repositories.
- Takes work from a task tracker (GitHub Issues first, Linear next) and has a planning loop that turns ideas into specs and issues.
- Workflows are code combining agents, deterministic tools and persistent data; they can change often without breaking runs in flight.
- Every step is inspectable: logs, agent transcript, wall time, human wait time, tokens and cost.
- Humans review in GitHub PRs; the UI follows progress and notifies you when something needs you.

- **Design:** `docs/spec/`, one file per section. Start from `docs/spec/README.md` and read only what your task points to.
- **Architecture:** `docs/ARCHITECTURE.md`, index of components and what exists in code today.
- **Decisions:** `docs/decisions.md`, implementation decisions, continued in `docs/decisions-2.md` and `docs/decisions-3.md` (new entries go in `docs/decisions-3.md`; design decisions are in `docs/spec/16-decisions.md`).
- **Work:** GitHub issues on `Kahncode/fact` (`fact:ready` issues are tasks the scheduler may start; labels in `docs/spec/12-integrations.md`). `tasks/backlog.md` holds ideas and problems not yet planned. The file tasks under `tasks/` are the M0–M2 bootstrap; `tasks/README.md` explains their format.

---

## Project structure

```
fact/
├── AGENTS.md, CLAUDE.md   instructions (CLAUDE.md is the @AGENTS.md shim)
├── fact.yaml              factory settings and project registry (the `fact dev` config)
├── pyproject.toml         uv workspace root, ruff/black/import-linter/pytest config
├── core/                  fact.core: settings, logging, DB models, migrations, artifact store, shared types
├── api/                   fact.api: FastAPI app
├── worker/                fact.worker: Temporal workers and activities
├── sdk/                   fact.sdk: step library and workflow base class that project workflows import
├── cli/                   fact.cli: the `fact` Typer command
│   (each package: src/fact/<name>/ and tests/)
├── scripts/               development scripts (openapi_snapshot.py, sdk_snapshot.py); scripts/tests/ tests the .claude/hooks scripts
├── web/                   React UI (from M4)
├── .fact/                 fact's own project config, workflows and prompts
├── docs/spec/             design, one file per section (start at README.md)
├── tasks/                 backlog.md, and the file tasks left from the M0–M2 bootstrap
├── .github/workflows/     CI (ci.yaml)
├── .agents/skills/        shared agent skills (canonical)
├── .agents/agents/        subagent definitions (canonical)
└── .claude/               hooks, settings; skills/ and agents/ are gitignored projections of .agents/
```

Some folders appear only as the M0 tasks create them.

Skills and subagents are edited only under `.agents/`. There is no cross-tool standard for subagent files, so `.agents/agents/` is our own convention: the canonical copy, in Claude Code's markdown-with-frontmatter format (the only harness we run today). The SessionStart hook `.claude/hooks/project_dot_agents.py` projects `.agents/skills` and `.agents/agents` into `.claude/skills` and `.claude/agents` (a symlink or junction, or a managed copy where linking is not possible); never commit or edit files under those two projections.

---

## Tech stack details

| Decision       | Choice                                         | Why                                                                        |
| -------------- | ---------------------------------------------- | -------------------------------------------------------------------------- |
| Language / env | Python 3.15, uv workspace                      | One lockfile, namespace packages `fact.*`                                  |
| Orchestration  | Temporal                                       | Durable workflows; deterministic workflow code, side effects in activities |
| API            | FastAPI, Pydantic v2                           | Plain routers, typed models                                                |
| Database       | SQLAlchemy 2 async ORM                         | Plain ORM, no extra abstraction layers                                     |
| CLI            | Typer                                          | `fact` command                                                             |
| Settings       | pydantic-settings + `fact.yaml`                | Layered config, `FACT_*` env overrides                                     |
| Lint / format  | ruff (`select = ALL`), black (line length 120) | Enforced by pre-commit                                                     |
| Boundaries     | import-linter (`[tool.importlinter]`)          | Package dependencies checked by pre-commit and CI                          |
| Tests          | pytest, pytest-asyncio (auto mode), pytest-timeout (60 s) | Per-package `tests/`; a deadlocked test fails with its stack       |

See `docs/spec/13-storage-and-stack.md` for the full stack rationale.

---

## Development commands

| Task                    | Command                                         |
| ----------------------- | ----------------------------------------------- |
| Install                 | `uv sync`                                       |
| Run all tests           | `uv run pytest`                                 |
| Run one package's tests | `uv run pytest core/tests`                      |
| Run a single test       | `uv run pytest path/to/test_file.py::test_name` |
| Run the API             | `uv run python -m fact.api`                     |
| Run Temporal, API, worker (detached, tracked in `<data_dir>/run/`; a restarted `fact dev` adopts them, a second one is refused) | `uv run fact dev` |
| Pin the factory version | `uv run fact use <ref>`                         |
| Run the pinned factory  | `uv run fact dev --pinned`                      |
| Run pinned and add a worker generation each time `main` or a project's home branch moves, runs going on | `uv run fact dev --follow main` |
| The same, but upgrade only when the fact version at `main` changes (how fact runs its own tasks) | `uv run fact dev --follow main --on version` |
| List registered projects | `uv run fact projects list`                    |
| Start a run for a task  | `uv run fact run task:<id>` or `gh:<owner/repo>#<n>` (`--force-deps`, `--project`) |
| List runs, with each one's build | `uv run fact runs` (`--project`, `--status`)    |
| Show a run, its build (`worker_version`, home SHA), its steps and why it waits | `uv run fact status <run id or workflow id>` |
| List the versions: worker generations newest first (current marked), their workers, each version's drainage and open runs, pins no generation uses, `pinned/current`, and whether `origin/main` is ahead of it (an upgrade due; no fetch); with the API down, the pins on disk alone | `uv run fact versions` (`--ref`) |
| Answer a run's open gate | `uv run fact gate <run> approve\|reject` (`--note`, `--gate`) |
| Send instructions to a run | `uv run fact steer <run> TEXT`               |
| Stop a run (then `fact run` can restart its task; a task has one active run at a time) | `uv run fact stop <run>` (`--reason`) |
| Stop a run at once, without its stop handling (terminates the workflow; works with no worker for its version; no handoff note, the workspace is kept and its path printed) | `uv run fact stop <run> --force` (`--reason`) |
| Turn the scheduler on/off (dev only), show it and preview its next tick | `uv run fact scheduler on\|off\|status` |
| Stop the factory's processes now (workers, then API, then Temporal; works with or without `fact dev`, which exits 0; Ctrl-C on `fact dev` does the same); open runs carry on at the next `fact dev` | `uv run fact shutdown` |
| Remove drained versions and ended runs: pins (`pinned/factory/<sha>`, `pinned/projects/<project>/<sha>`) no current, running or draining generation (nor the running `fact dev`) uses, their Temporal versions and generation records, `.trash-` leftovers, exited processes' records (only while `fact dev` is stopped), then `git worktree prune`, then the artifacts and step logs of every ended run (open runs never; their database rows and costs stay), then in Docker those runs' containers `fact-run-<run_id>` and volumes `fact-ws-<run_id>` and the sandbox images (`fact-sandbox/*`, labelled `fact.sandbox`) no remaining project pin names (skipped, and said so, without Docker); safe at any time | `uv run fact cleanup` (`--dry-run`) |
| The same, keeping the files and sandboxes of runs that ended within the cutoff (a time filter only) | `uv run fact cleanup --older-than 30d` |
| Wipe the factory's data under `data_dir` (database, `temporal.db`, artifacts, step logs, workspaces, `repos/`, pins, `run/`) and every sandbox container, volume and image fact made in Docker; refuses while `fact dev` runs; `.env`, the source tree and GitHub labels stay (`fact:needs-human` issues stay held) | `uv run fact reset` (`--yes`, `--dry-run`) |
| Run every ready task    | `uv run fact dev` (the scheduler is on unless `fact scheduler off` turned it off; an API restart keeps it) |
| List unread notifications | `uv run fact inbox` (`--all` includes read)   |
| Mark a notification read | `uv run fact inbox read <id>`                  |
| Check GitHub App access | `uv run fact github check <owner/repo>`         |
| Create fact's labels on a repo | `uv run fact github labels sync <owner/repo>` |
| Regenerate the OpenAPI snapshot `api/openapi.json` (after an intended API change; `api/tests/test_openapi_compat.py` fails until you do) | `uv run python scripts/openapi_snapshot.py` |
| Regenerate the SDK API snapshot `sdk/api-snapshot.json` (after an intended change to `fact.sdk` or the `.fact/project.yaml` schema, once the version in the root `pyproject.toml` moved; `sdk/tests/test_api_snapshot.py` fails until you do, and the script refuses while the version has not moved far enough) | `uv run python scripts/sdk_snapshot.py` |
| Lint (autofix)          | `uv run ruff check . --fix`                     |
| Format                  | `uv run black .`                                |
| Check package boundaries | `uv run lint-imports`                          |
| Install git hooks       | `uv run pre-commit install --install-hooks`     |

**Prerequisites:** Python 3.15 and uv; the Temporal CLI (`temporal`) on PATH for `fact dev`; Docker Desktop (Linux containers) running, since fact's own project runs on the `docker` pool (`.fact/project.yaml`) and the worker refuses to start without it; `CLAUDE_CODE_OAUTH_TOKEN` in `.env`, made once with `claude setup-token`, which agent sessions in the container sign in with. Copy `.env.example` to `.env` for local secrets.

---

## Key patterns and conventions

- Packages share the `fact.*` namespace; dependencies point inward: `api`, `worker`, `sdk`, `cli` depend on `core`, and `worker` also on `sdk`.
- Package boundaries are import-linter contracts in `[tool.importlinter]` of `pyproject.toml` (the dependency direction above, clients never import `fact.sdk`, only `fact.core.tasks` imports `FileTaskSource`), checked by `uv run lint-imports` in pre-commit and CI; `sdk/tests/test_workflow_imports.py` checks that `.fact/workflows/` imports only `fact.sdk` and `fact.core` from fact. Fix a violation rather than loosen a contract; an exception goes in `ignore_imports` with a follow-up issue.
- Temporal: workflows are deterministic and orchestrate only; every side effect is an activity.
- Large data (logs, transcripts, diffs) goes to the artifact store; Temporal payloads carry references.
- Project workflows import the step library from `fact.sdk`, subclass its workflow base class (`fact.sdk.Workflow`, `FactWorkflow` in `fact.sdk.base`) and are decorated with `@fact.sdk.workflow(name)`, which applies `workflow.defn` and the framework's own run method: a project writes only `async def steps(self)`, never `@workflow.run` (`fact.sdk.lifecycle`). The framework runs the lifecycle steps around it: it records the start and the end, reports to the task, handles stop and handoff, tears the workspace down, sends the run-end notification (`run_failed` for `failed` or `needs_human`, `prs_ready` with the change set open, `run_finished` otherwise, nothing for a change set fact merged itself) and posts the cost comment. A Temporal failure escaping `steps()` ends the run `failed` (and fails the workflow once that is recorded); a project never catches `FailureError` or `ActivityError`.
- Stages are declared once, as class attributes (`Stage(label, kind)`, or a step type: `Agent`, `Checks`, `ChangeSet`), each one's id its attribute name; the stage manifest is derived from them plus the lifecycle stages (`prepare`, `setup`, `needs_human`, `answer`) and the stages of composite steps (`ChangeSet`'s are the framework's: `open_pr` ... `review_reply`) at class creation (`fact.sdk.stages`), so a stage id is never written twice. There is no `@stages`.
- The framework's state lives on the run (`fact.sdk.run.Run`, `FactWorkflow.fact_run`, made on first use): input, attempts, the default workspace (prepared and set up the first time a step needs it, `Run.workspace()`; a project never passes a workspace), the PRs, PR text, check results and outputs. The former SDK mixins are components it owns (`run.human`, `run.agents`, `run.pull_requests`, ...; `fact.sdk.component.Component`); `FactWorkflow` subclasses nothing and has no `__init__`, so a subclass needs no `super().__init__()`.
- Step types (`fact.sdk.steps`, `fact.sdk.checks`): `await self.<agent>(context)` runs a session and returns an `AgentResult` (its `answer` parsed as the step's model); a required step that does not pass raises `RunEnded` (`fact.sdk.outcomes`), which the lifecycle turns into the run's end (`needs_human` if it needs a person, else `failed`); `required=False` logs it and goes on, a failed activity included. `Checks` loops its slots `run`, `fix` and `on_exhausted`; out of fixes, or after a fix that does not pass, the default asks at the `needs_human` gate: approve loops again, reject ends the run `needs_human`; a fix a person stopped, or whose activity failed, ends the run at once. `ChangeSet(ci_fix=Agent(...), max_ci_fixes=2, on_green="merge"|"wait", rework=stage)` (`fact.sdk.change_set_step`, its path in `fact.sdk.change_set_flow`) runs the change set from its PRs to its end and returns the change set output: its slots `describe` (PR title and body: the default fills the project's `.fact/templates/pr_body.md`, else the default template, through the `describe_change_set` workspace activity), `open` (push, open or update the PRs), `ci_fix` and `merge`, each replaceable by a callable; built in are the CI loop, the base merged only on a GitHub conflict or a merge refused as out of date, the head-SHA guard, then classify and merge or wait for review; a review whose `review_reply` decides `implement` calls the workflow's `rework(context)`. The framework adds only its footer to whatever body `describe` wrote (`## Review` once classified, the `<!-- fact:footer -->` marker, the issue link, the run link; `fact.worker.pr_body.full_body`) and the cost comment.
- Run outcomes are generic (`RunOutcome`: `succeeded`, `nothing_to_do`, `failed`, `needs_human`, `stopped`): `steps()` returns None (`succeeded`, or `nothing_to_do` when no step recorded an output) or a `RunResult` to end another way; the framework trims its summary and other payload text, so a project never calls `limit_text`. What a run produced is its outputs (`RunOutput`, table `run_outputs`, `PUT/GET /api/v1/runs/{id}/outputs[/{key}]`, recorded through `LifecycleSteps.record_output` (the run's `lifecycle`) and the `record_output` control activity): the change set is one, with its own state (`open` from every push, `merged` or `closed` once its PRs are, `ChangeSetState`). The task event and the teardown key on the outcome plus that state: the workspace goes only when the run succeeded (or had nothing to do) and every output is pushed. `fact runs` and `fact status` show the outputs. Gate ids are the framework's: `<stage>-<attempt>`, unique within the run (`self.gate(kind, details)`).
- Long waits hold no worker slot: no activity runs longer than one poll. `wait_for_ci` is one poll per activity with a 30 s workflow timer between (`PullRequestSteps.wait_for_ci`, at most an hour, so its history stays small); `wait_for_review`, which may last 30 days, is one round per attempt with Temporal's retry timer between rounds, so its history does not grow per poll (a workflow timer per poll would pass Temporal's 51,200-event limit within days). What polls share between activities (ETags, permission lookups) is a process-local cache (`fact.worker.poll_cache`).
- When editing a workflow, do no unnecessary work and add no artificial waiting: react to events rather than polling (webhooks once hosted), keep poll intervals short, and read state from its single source of truth (a PR's state from GitHub) instead of copying or predicting it. Keep the graph simple: states that loop over the same steps, not special-case paths. See "Workflow design principles" in `docs/spec/06-workflow-authoring.md`.
- Queue names, activity names and activity inputs live in `fact.core.activity_contract`; `fact.sdk` calls activities by name and never imports `fact.worker`.
- Every activity's mechanics are declared once, in its `ActivitySpec` (`ACTIVITY_SPECS` in `fact.core.activity_contract`): zone (`control`, or `workspace`: the queue its `WorkspaceHandle.task_queue` names), default maximum duration, retry and cancellation. `fact.sdk.activities.call_activity` (through `Run.activity`) is the only `workflow.execute_activity` in `fact.sdk` (`sdk/tests/test_activities.py`); a step passes at most its own `max_duration`. A new activity needs a spec, or the worker refuses to register it.
- Every activity heartbeats through the worker (`fact.worker.heartbeats.HeartbeatInterceptor`, every 30 s; heartbeat timeout `HEARTBEAT_TIMEOUT`, 2 min): an activity never heartbeats itself, and hands progress it wants kept to `heartbeats.report(...)` (the agent step's `(progress, session_id)`).
- Workflow handler names for people (`answer_gate` update, `status` query, `steer` signal) and their models live in `fact.core.gates`; clients call them by name and never import `fact.sdk`. They are defined on `FactWorkflow` and call the run's `human` component.
- Agent sessions run through `AgentSteps.session` (`fact.sdk.agents`, the run's `agents` component; the `Agent` step type and the library steps call it; resume rules in `fact.sdk.sessions`). A step the Claude usage limit refused ends `rate_limited`; `session` marks the run `waiting` (`record_run_waiting` control activity, `WorkflowStatus.waiting`), sleeps on a durable timer until the step's `resume_at` and resumes the same session, up to `MAX_LIMIT_PAUSES` (20) times, counted apart from `MAX_RESUMES`, then the step ends `needs_human`. Project workflows never see `rate_limited`.
- A person is asked on the task, never only in fact (`fact.sdk.asking`, through `AgentSteps.session`; `classify` and `converse` sessions pass `ask=False`): an agent answering `blocked` with a `question` (the shared answer schema, `fact.worker.prompts.BASE_OUTPUT_SCHEMA`) opens a `needs_human` gate, whose `gate_opened` posts the question on the issue with `fact:needs-human`, saying to answer by mentioning the App (`@<slug>`, from the `app_slug` control activity). While it is open, `wait_for_answer` (control, every 60 s) returns maintainers' new comments mentioning the App (case-insensitive; anyone else's mention gets one `fact[bot]` reply, `fact.worker.outsiders`, any other comment is ignored), and each batch runs one `answer` session (`converse` with `mentioning_app`): `continue` answers the gate and resumes the blocked session with its `instructions` and the thread, `ask` posts its `reply` and waits again, `stop` ends the run `needs_human`. `fact gate approve|reject` answers it too and wins (the wait is cancelled); a file task waits on `fact gate` only. `blocked` without a `question`, and a loop out of attempts (base sync, CI), end the run `needs_human` with no gate; checks out of fixes ask at the `needs_human` gate (`Checks`' `on_exhausted`). `approve_plan` is still a plain gate.
- fact has one semver version, in the root `pyproject.toml` (every workspace package takes it, hatch `dynamic` version), read at runtime as `fact.core.version.VERSION`; before 1.0 a breaking change moves the minor, a compatible one the patch, and there are no git tags. A change that affects projects moves it: `sdk/api-snapshot.json` (`fact.sdk.api_snapshot`, regenerated by `scripts/sdk_snapshot.py`) holds the public `fact.sdk` names and signatures and the `.fact/project.yaml` JSON schema, and `sdk/tests/test_api_snapshot.py` fails when it changes and the version does not, or when a breaking change (removed, changed, newly required) moves only the patch, also against the snapshot on `origin/main` (skipped without it), so a hand-edited snapshot does not pass. Each `.fact/project.yaml` declares the range it works with (`fact: "~0.1"`, npm syntax, required; `fact.core.version.in_range`). A project whose range excludes this fact version is refused (`fact.core.project_config.incompatible`): the worker's loader logs `workflow_load_failed`, sends one `error` notification and serves every other project; the scheduler holds its tasks `incompatible` and `POST /runs/start` refuses (409), both from the config the API reads or from the newest generation's record of the projects its worker refused (`fact.core.generations.refused_incompatible`).
- A published API never changes: `api/openapi.json` is the committed OpenAPI snapshot and `api/tests/test_openapi_compat.py` (`fact.api.openapi_compat`) fails on any removed or changed path, method, parameter, field or type, and on any addition until the snapshot is regenerated. Break compatibility only when the task asks for it.
- Experiments (`docs/spec/06-workflow-authoring.md`, Experiments) are declared under `experiments` in `.fact/project.yaml` and assigned once per run at its start (`fact.core.experiments.assign`: SHA-256 of `<experiment>:<run_id>` over the variants' cumulative probabilities); only those that gave a variant are kept, stored in `runs.experiments` and passed in `RunInput.experiments`. Workflow code reads them as `FactWorkflow.experiments`; an activity (or a harness it runs) reads them with `fact.worker.experiments.run_experiments()`, carried in a Temporal header by the workflow worker's `fact.sdk.experiments.ExperimentsInterceptor`: never add them to an activity input. Code branches only on its own experiment's key being there. The one experiment today, `claude_entrypoint`, sets `CLAUDE_CODE_ENTRYPOINT` from its payload in `ClaudeCodeHarness`; the worker's own `CLAUDE_CODE_ENTRYPOINT` is never inherited (`runners.process.NOT_INHERITED`).
- Every agent step reports the usage windows it saw to `PUT /api/v1/usage/claude` (table `usage_windows`); `GET /api/v1/usage` lists them.
- Stopping a run (`fact stop`) cancels its workflow; the framework's lifecycle turns the cancellation into outcome `stopped` (`fact.sdk.stop.StopSteps`, `Run.raise_if_stopped`), so project workflows need no stop handling of their own. `fact stop --force` terminates it instead, and the stop route (`fact.api.routers.human`) records the end and the hold itself.
- Once CI is green, `ChangeSet` (with `on_green="merge"`) classifies (`fact.sdk.classify`) and routes the change set: `classify_signals` (path globs from `.fact/project.yaml` `classify`, the OpenAPI snapshot's diff) and a read-only `classify` session decide `auto_merge` or `human_review` (`fact.sdk.classification.decide`), and `label_prs` labels each PR `fact:auto-merge` or `fact:needs-review` with a `## Review` section. `ChangeSet` merges an `auto_merge` change set itself (its `merge` slot: `merge_change_set`, head-SHA guard) when the project's `auto_merge` is on; that run ends `succeeded` with its change set `merged` and no notification (`merged_by_fact`). Anything else is relabelled `fact:needs-review`, notified once with `prs_ready` and its reasons, and follows GitHub's review flow (`ReviewWaitSteps.until_reviewed`, `fact.sdk.review_wait`): each attempt of the `wait_for_review` control activity reads each open PR and its reviews once and returns the round's events, one per PR, or fails `NOTHING_YET` for Temporal to retry 60 s later (`POLL_RETRY`) (`merged`, `closed`, `approved` on the PR's head, or `changes_requested`); only reviews and comments by maintainers (`write`, `maintain` or `admin` on the repository, `fact.worker.reviews.Maintainers`) count, anyone else's is ignored, never handled nor shown to a session, and gets one fixed `fact[bot]` reply saying so (`fact.worker.outsiders`); every review it returns goes into `handled_reviews` (workflow state), so none is acted on twice, and reviews submitted before the run started are ignored (a reused PR's earlier runs answered them). An approval waits for CI on that head (a CI fix moves the head, so it needs a new approval) and merges that PR alone with the project's `merge_method`, whatever `auto_merge` says. A review requesting changes gets one `review_reply` session through the `converse` library step (`fact.sdk.converse`: `collect_comments`, a read-only session without a GitHub token, `post_replies` as `fact[bot]`, never resolving threads); `implement` runs the chain again from implement on the same PR (never classified again), `reply` changes nothing, then review is re-requested from the reviewer (`request_review`). The run ends once every PR is merged or closed (single repository only for now).
- The cost comment is posted once, by the framework's lifecycle (`fact.sdk.lifecycle`), as the last step of every run ending with a PR (stopped and failed included); project workflows don't post it themselves.
- Usage data is only ever what a harness reported: tokens and cost come from Claude Code's messages, never estimated or defaulted. An unknown cost is NULL (`Usage.cost_usd = None`, `steps.cost_usd` NULL), never 0; totals sum known costs and count the missing ones (`runs.cost_unknown_steps`).
- `python -m fact.worker` loads each project's `.fact/workflows/` from a detached checkout of its default branch at `pinned_dir/projects/<project>/<sha>` and runs them on queue and deployment `wf-<project>` (`workflow_queue`), pinned to build id `<factory SHA[:12]>+<config version>` (the config version is the git tree hash of `.fact/` at the loaded SHA, so commits outside `.fact/` keep it; the factory SHA routes, as there are no tags before 1.0); the `control` and `sandbox` activity workers join each project's version, so a run's activities run on its own build, and `record_run_started` records the run's `fact_version`, `config_version` and `home_sha`. With `--generation <id>` it serves a worker generation (`<data_dir>/run/generations/<id>.json`, `fact.core.generations`): each project at the home SHA (and its config version) recorded at the generation's first start, and only the newest generation makes its versions current (see `worker/README.md`). Workflow changes apply with the next generation (`fact use`).
- The scheduler is the only background job, and it runs in the API, not in Temporal (Temporal runs only project workflows): `run_tick()` (`fact.api.scheduler`) reads the ready tasks (file tasks or `fact:ready` issues), plans them and starts each through `start_task`, the code of `POST /runs/start`, with `scheduled: true`, in `plan` order within each project's runner pool cap, `runner_pool.max_concurrent_runs` (its `.fact/project.yaml`, default 2, read with the config the tick already loads; it counts runs queued, running or waiting, and is the only concurrency cap) (`fact.core.scheduler`, `fact.api.scheduler`). `plan` orders each project's tasks by effective priority (`Task.priority` from `priority:*` labels, the highest when several, or a file's `priority:`; default `medium`; raised to that of every ready task of the project waiting on it, `effective_priorities`), then depth, then id; projects take turns in name order, each filling only its own pool. A tick plans from each project's kept listing (`fact.api.listings`, in `SchedulerRuntime`, process-local): it reads a project's task source again only when that listing is empty, older than `concurrency.listing_max_age_seconds` (600), missing a `priority:urgent` ready issue (`TaskSource.urgent_ready`: one call GitHub filters by both labels, at every tick in between; a `files` source has none), or after one of its starts was refused, and never while its pool is full; run history and active runs come from the database at every tick, and the preview plans from the kept listings too (each project's `listed_at`). A tick that finds another running in the process (`asyncio.Lock`) returns at once (`skipped`). `scheduler_refusal` refuses (409) a scheduled start whose issue carries `fact:needs-human`, whose task has a run in progress (a file task: any run not failed), is failure-capped, or whose project's pool is full; the tick logs a refused start and skips it. Every start, scheduled or manual, reads the task afresh and refuses (409) one closed in its source (`TaskCheck.closed`, `TaskSource.is_closed`), since a tick's listing may predate the close.
  - Triggers: `POST /api/v1/scheduler/tick` runs one tick in every environment; outside dev it is the only one (an outside cron or a webhook). In dev only (`settings.is_dev_environment()`: `local`, `test`, `dev`), the lifespan starts a loop (`fact.api.scheduler_loop`) that ticks every `concurrency.scheduler_interval_seconds` (30) while the scheduler is on: read from the database at every tick (table `scheduler_switch`, `fact.api.scheduler_switch`; no row means on), so an API restart (an upgrade) keeps it, flipped by `fact scheduler on|off` (`POST /scheduler/on|off`, mounted only in dev); the last tick stays in memory. The worker deletes a leftover `fact-scheduler` Temporal Schedule at start (`fact.worker.scheduler`).
  - The label is the hold: an issue carrying `fact:needs-human` is never started (`Hold.NEEDS_HUMAN` in the preview). The run ends the scheduler does not retry (`stopped`, `needs_human`, `nothing_to_do`, and `succeeded` with the change set still open or closed: task events `pr_opened` and `closed`) add it through `report_status` (`fact.core.tasks.events.hold`, keeping `fact:ready`), comment why and how to release it, and send one `task_held` notification (`FactWorkflow.report_end`, dedupe `<run id>:held`); no run end removes it. `fact run` on such an issue removes it before starting (`_release` in `fact.api.routers.run_start`).
  - Run history (`run_history_hold`): a task with a run in progress is not offered. A task whose runs failed is retried until `concurrency.max_failed_runs` (3) failed in a row, counted back to the latest manual run (`Run.trigger` `manual`|`scheduler`), then held `failure_cap`; on an issue the tick then adds `fact:needs-human`, comments and records a `task_held` notification on the last failed run, once per streak (`fact.api.failure_cap`); a person removing that label releases the streak (`released`). For an issue nothing else in its history holds it; a file task (no labels) whose last run ended any way but `failed` is not offered (a person restarts it with `fact run`).
  - Usage gate (`claude.usage_gate`, off when `ANTHROPIC_API_KEY` is set in the API's environment): only when a tick has something to start, it asks `fact.api.usage_gate.UsageGate` (`app.state.scheduler.gate`), which keeps the last answer in the API process and reads usage with the local Claude Code login (the API runs on the same machine). A window at or above `1 - claude.reserve.*` (`five_hour` 0.10, `weekly` 0.05) starts nothing, with no further call until its reset plus 90 s; unreadable usage logs an error and runs start as usual. Runs already going are never touched.
  - `fact scheduler status` previews the next tick (`GET /api/v1/scheduler/preview`, the same `plan`): start order, each task's priority (and effective priority when higher), its `Hold` (`needs_human`, `parent`, `dependency`, `failure_cap`, `cap`, `usage`, `incompatible`) and the gate's last answer (`UsageGate.last`), with whether the scheduler is on and its last tick (`GET /api/v1/scheduler`). The preview never calls the usage endpoint.
  - Keep-awake (`worker.keep_awake`, Windows only): the worker holds `SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)` while `GET /scheduler/active` counts a run, polled every 60 s on the event-loop thread (`fact.worker.keep_awake`); never call it through `asyncio.to_thread` or an executor.
- Tasks are read and reported through the async `TaskSource` protocol from `fact.core.tasks.source_for(project_config, settings, root)`: `FileTaskSource` for `files`, `GitHubIssuesSource` for `github` (open `fact:ready` issues whose every ancestor is `fact:ready`, with open sub-issues as dependencies and every ancestor's blocked-by links and `Depends on` lines as its sub-issues' dependencies; a parent runs by its work type, `type:epic` being for people, and the tick closes a finished parent without one; write-backs comment, label, edit the context section and close the issue). Keys carry their source (`task:M1-02`, `gh:owner/repo#12`; parse with `parse_key`, branch from `branch_name`). Only `fact.core.tasks` (and tests) import `FileTaskSource`. A project's local checkout comes from `fact.core.settings.project_path(ref)`.
- Workflows tell the task's source what a run does only through `TaskStatusSteps.report(event, ...)` (`fact.sdk.task_status`, the run's `tasks`), which runs the `report_status` control activity best effort; `fact.core.tasks.events.report` maps each `TaskEvent` to labels, comments and closing. Never call a `TaskSource` write-back from elsewhere in a run.
- Each package owns its tests in its own `tests/`. Write, change and review tests by the `testing` skill (`.agents/skills/testing/SKILL.md`): only tests that earn their place, deterministic and fast.
- Logging goes through `fact.core.logging` (structlog): call `configure_logging(env, level)` once at process start, get loggers with `get_logger(name)`, and wrap run/step work in `bind_run(run_id, step_id)` so every line carries `run_id`.
- Factory settings come only from `fact.core.settings.get_settings()`, which loads `fact.yaml`; how a project's tasks run (routing, `step_defaults`, its `runner_pool`) is project config in its `.fact/project.yaml` (`fact.core.project_config`), never in `fact.yaml`. Step limits default in `fact.sdk.step_defaults`; a project's `step_defaults` overrides any value. There is no factory-wide run cap: concurrency is the runner pool's `max_concurrent_runs`, per project.
  - Priority, low to high: defaults, `fact.yaml`, `fact.<env>.yaml`, `.env`, `FACT_*` env vars with `__` nesting.
  - `FACT_CONFIG` points at another `fact.yaml`; `.env` is read from the same folder. Tests ignore it: the root `conftest.py` unsets it, so they always read this checkout's `fact.yaml`.
  - `${VAR}` in YAML expands from the environment or a file path.
  - Settings are frozen; an app may subclass `Settings` via `override_settings_class`.
  - Clients (worker, CLI) reach the API at `settings.api_url`; don't build the URL from `api.host`/`api.port` yourself.
- Clients retry while the API restarts (`fact.core.http_retry`): every worker call to the API goes through `fact.worker.client.api_http` (connection errors and 502/503/504, with backoff, for 60 s; `StepReporter` also retries a streamed upload on those for as long), and the CLI's `projects.make_client` for 5 s, then prints "Is `fact dev` running?".
- GitHub access goes through `fact.core.github`: one `GitHubApp` per process from `shared_app(settings)` (its token caches are per instance), tokens from `installation_token(owner/repo)` (or `repositories_token(full_names, permissions)` for one token scoped to several repositories and permissions, as `DockerRunner` hands each command), HTTP via `github_client`. A polling loop opens its clients with one `ETagCache` (`api_client(token, etags)`), so a repeated GET is conditional and an unchanged resource (`304`) costs no rate limit. Never log or print a token.

---

## Dogfooding

fact works on its own tasks, so the running factory is never the code an agent edits: it runs from a pinned checkout, and agents only work in clones under `workspaces_dir` (`<data_dir>/workspaces`). `LocalRunner.prepare` refuses a workspace inside `pinned_dir` or inside the factory checkout that is running.

- **Pin a version:** `uv run fact use main` fetches `origin`, checks `origin/main` (or any branch, tag or SHA) out as a detached worktree at `<data_dir>/pinned/factory/<sha>`, copies this tree's `.env` into it, runs `uv sync --locked` there and writes the SHA to `<data_dir>/pinned/current`.
- **Run fact on its own tasks:** `uv run fact dev --pinned` starts Temporal here and the API and workers from the pinned version (the checkout's own `.venv` Python, without the venv activation `fact dev` was started with), reading the pinned checkout's own committed `fact.yaml` (and `.fact/project.yaml`, as `path: .` resolves there) and the copy of this tree's `.env` that `fact use` puts there on every pin, so config always matches the code that reads it. Then `uv run fact run gh:Kahncode/fact#<n>`, or let the scheduler start ready tasks (on on a fresh database; `uv run fact scheduler off` stops it, across API restarts, until `fact scheduler on`). Once CI is green, `Standard` classifies and labels its PR (`fact:auto-merge` or `fact:needs-review`); a `fact:auto-merge` change set is merged by fact (`auto_merge: true` in `.fact/project.yaml`) and the run ends `succeeded` (change set `merged`) with no notification, a `fact:needs-review` one notifies `prs_ready` and waits for you; `main` is merged into the branch only when GitHub says the PR cannot merge (it conflicts, read while waiting for CI, or the merge is refused as out of date): `sync_base` makes a merge commit, conflicts go to a `resolve_conflicts` agent session, then it pushes, waits for CI and merges again, at most twice; when GitHub refuses the merge otherwise (such as branch protection requiring an approval) the PR is relabelled `fact:needs-review`, you are notified and the run stays open (`waiting`, stage `wait_for_review`): approve the PR on GitHub and fact merges it once CI is green on its head; request changes and a `review_reply` session answers in the threads (and reworks the change when it agrees); or merge or close it yourself. After merging fact changes, run `fact use main` again: a running `fact dev --pinned` picks the new pin up by itself.
- **Follow main (hands off):** `uv run fact dev --follow main [--on commit|version]` (VS Code: `fact dev (follow main)`, which runs `fact use main` first and passes `--on version`) runs the current pin, or pins `main` first when nothing is pinned, and every 60 s fetches `origin/main` and asks each registered project's home for its default branch (`git ls-remote`; `fact.cli.follow`). When `main` moved past the newest generation's pin (with `--on version`, only when the root `pyproject.toml` version at `origin/main`, read with `git show`, differs from the pin's: `main moved to fact 0.3.0 (pinned 0.2.1): pinning it`; a commit that keeps the version changes nothing and prints nothing; `--on` without `--follow` is an error), it pins `main` (`fact use`), restarts the API from the new pin and starts the new generation's worker next to the old ones; when only a project's home moved (a `.fact/workflows/` change in another repository), it starts a new generation of the same pin and leaves the API alone. It never turns the scheduler off and never waits for runs: runs already going finish on their own generation, new ones start on the new one once its worker made its versions current. Nothing more is added while the newest generation's worker is not through its start (`<data_dir>/run/generations/<id>.starting`, removed by the worker); if that worker exits first, the generation is deleted, the previous one stays current, the failure is printed and the next check tries again (`Generations.exited`). A failed check or pin is printed and retried at the next check; a rollback is `fact use <older ref>`. When a migration between the newest generation's pin and the new one is `breaking` (or the old head is not an ancestor of the new one), the upgrade is breaking (`fact.cli.breaking`, state in `<data_dir>/run/upgrade.json`, and a `fact dev` that starts with that file finishes it): the new pin is prepared but not made current, the scheduler is turned off, each open run is stopped (reason `breaking upgrade`) and waited for until it shows `stopped`, then the pin is made current and its generation started (the API migrates); once its worker is through its start the older generations are stopped and forgotten, each recorded task is started again as a manual start (with `override_deps`; it releases the hold and the new run gets `$handoff`; a refused start is logged and skipped) and the scheduler goes back to its previous state. No check runs meanwhile; a run that will not stop keeps it waiting (`fact stop --force` it by hand). A pin made current after the upgrade made its own current (`fact use`, such as the VS Code task's) replaces it: the upgrade goes on to that pin rather than setting its own back. `fact dev --pinned` and `--follow` run their own CLI from the newest pin (`fact.cli.relaunch`): the `fact dev` you start is a launcher that runs `fact dev --in-pin` from the pin's `.venv`; when a new pin changes `cli/` or `core/`, that one exits leaving every process running and the launcher starts it again from the new pin, which adopts Temporal, the API and the workers through their records. A pin older than `relaunch.py` is supervised by the launcher itself. Killing the launcher makes the `fact dev` it runs exit within 5 s, its processes left running.
- **Stop the factory (before a reboot):** `fact shutdown` (or Ctrl-C on `fact dev`) stops the processes, not the runs: it writes the stop file of every process recorded in `<data_dir>/run/` (`fact.cli.shutdown`), the workers first, then the API, and once they have exited it stops Temporal; a running `fact dev` sees the stop file and exits 0. It does not wait for runs to end: a worker's graceful stop ends a running agent step `AGENT_INTERRUPTED`, other activities retry once their heartbeat times out, and the runs stay open in Temporal and carry on at the next `fact dev` (the agent step resumes its session). Killing `fact dev` alone leaves its processes running for the next one to adopt.
- **Upgrade while runs go on:** `fact dev --pinned` runs one worker process per *worker generation* (a factory pin plus each project's home SHA, `<data_dir>/run/generations/<id>.json`; `fact.cli.generations`): the newest, which is current, plus every older one Temporal still reports a version of current, ramping or `DRAINING` for (runs pinned to it), each from its own `pinned/factory/<sha>` and `.venv`, as `worker-<id>`. `fact use <ref>` while it runs makes it restart the API from the new pin and start the new generation next to the old ones within 15 s (the follower does it at once); new runs start on it, and a run already going (waiting for review, say) ends on its own generation. A generation whose versions are all `DRAINED` has its worker stopped gracefully (Temporal checks drainage every few minutes), and so has an older one whose build ids are all the newest's once that one started (a home commit outside `.fact/`); `fact cleanup` removes such a superseded generation's record and pins but not the versions it shares. A record from a pin before config versions (no `configs`) keeps its `<factory>+<home SHA>` build ids. `uv run fact versions` shows where an upgrade stands: each generation (current marked), whether its worker runs, each version `current`, `draining` or `drained` and the open runs it still holds, and whether `origin/main` has moved past `pinned/current` (an upgrade due): a generation listed with open runs is still in use, and `fact cleanup` keeps it. After `fact shutdown` or a reboot, `fact dev` starts every generation that still has runs; only the newest is current. `fact stop` is handled by the run's own generation. A run whose version no worker serves (its pin deleted, or started before M2-06) never processes a stop: `uv run fact stop <run> --force` terminates its workflow in Temporal, and the API records the run `stopped` (reason `forced`, in a `run_stopped` event) with its end time and holds the task as a stopped run does (`fact.core.tasks.events.report`, `fact:needs-human` on an issue). No handoff note is written and the workspace stays: delete the `<data_dir>/workspaces/<run_id>` it prints by hand. A run already gone from Temporal (terminated by hand) is recorded the same way. Plain `fact dev` (source tree) runs one unrecorded worker at the projects' heads: runs pinned to an older version wait there.
- **Restart a task on newer code:** `uv run fact stop <run> --reason "..."`; the run ends `stopped`, writes a handoff note (`runs/<run_id>/handoff.md` in the artifact store), tears its workspace down and keeps its remote branch and PR. Then `fact use main` and `uv run fact run gh:Kahncode/fact#<n>`: the new run resumes the task branch from `origin`, reuses the open PR and gets the note as `$handoff` in its prompts. Local commits the stopped run never pushed are lost.
- **If a run goes wrong:** stop it as above, or stop `fact dev` (Ctrl-C), fix or finish the task by hand with Claude Code in this source tree, and pin the new version with `fact use main` once the fix is merged. A run that does not end `succeeded` or `stopped` (failed, needs_human, including CI still red on its open PR) leaves its workspace in `<data_dir>/workspaces/<run_id>`, its own clone still holding any unpushed commits; the task's next run clones afresh, on the same branch from the remote, and reuses the PR. `fact cleanup` removes it (and its container and volume on `docker`) once you no longer need it. Plain `uv run fact dev` runs from the source tree for developing fact by hand.

---

## Agent skills

### Issue tracker

Tickets are GitHub issues on `Kahncode/fact`, specced in the issue body: leaf issues are created `fact:ready`, parent issues `fact:planned` (the parent's label gates its sub-issues). See `docs/agents/issue-tracker.md`.

### Triage labels

The five triage roles map onto fact's own labels (`fact:planned`, `fact:ready`), assignment and close reasons. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context, with `docs/spec/05-domain-model.md` as the glossary and the decisions files as the ADR log. See `docs/agents/domain.md`.

---

## Project-specific rules

- Python 3.15, uv. Run things with `uv run ...`.
- No backwards compatibility before 1.0: databases are reset often, so don't fix up stored data, keep aliases or deprecated names, or add compatibility shims for old payloads, APIs or configs. Schema changes still get a new migration (past migrations stay untouched).
- Migrations are additive: two worker generations share one database, so a migration keeps the previous generation working. It adds tables, nullable columns and columns with a `server_default`. One that drops or renames a table or column, alters a column (type, nullability, default), adds a constraint to an existing table or a NOT NULL column without a server default is *breaking* and sets `breaking = True` at module level; `core/tests/test_migrations_additive.py` (`fact.core.migration_rules`) fails on one that does not (declare each `sa.Column` inline in `add_column`, so it can be read). Avoid breaking migrations: under `fact dev --follow` one stops every open run, upgrades, and starts their tasks again (`fact.cli.breaking`).
- Every script is Python. Never bash, never make, no `.sh` or `.bat` files.
- It must run on Windows, macOS and Linux: use `pathlib`, no shell-specific syntax, and run subprocesses with argument lists, not shell strings.
- Business logic lives in Python, explicit in code: no stored procedures, triggers or logic hidden in SQL.
- Plain, mainstream code over clever abstractions: plain SQLAlchemy 2 async ORM, plain FastAPI routers, Pydantic v2 models. Don't build frameworks.
- Temporal workflow code is deterministic: no I/O, clock or randomness in workflows. All side effects go in activities.
- Runs must survive a worker or process restart. Never keep state a run's correctness or coordination depends on in process memory (no per-run lock dicts like `defaultdict(asyncio.Lock)`, no in-memory registries keyed by run, no assuming a retry lands on the same process). Keep it in Temporal, the database, the artifact store or on disk (git's state in the worktree); coordinate with heartbeats and heartbeat timeouts, `WAIT_CANCELLED`, idempotent activities that resume partial work, and the external system's own locks (git `index.lock`). A process-local cache is fine only if losing it changes nothing but speed.
- Never put logs, transcripts or diffs in Temporal payloads. Store them in the artifact store and pass references.
- Secrets live only in `.env` (git-ignored). Never commit keys or tokens.

---

## Critical rules

### 1. Ask before deploying

- Never auto-deploy, even if the fix seems simple.
- Wait for explicit confirmation ("yes, deploy this").

### 2. Quality gates

- No file over 300 lines; split if larger.
- No function over 50 lines; extract helpers.
- `ruff`, `black`, `lint-imports` and `pytest` must pass before committing.

### 3. Git workflow

Branch first, before editing any files (planning sessions that only edit docs follow `docs/agents/domain.md` instead: each works in its own temporary worktree under `.claude/worktrees/`, detached at `origin/main`, pushes straight to `main` and removes the worktree when done; there is no shared `planning` worktree or branch):

```bash
git checkout -b feat/<task-name>
```

- `feat/<name>`: new features
- `fix/<name>`: bug fixes
- `docs/<name>`: documentation
- `refactor/<name>`: refactors

Commit messages and PR titles follow [Conventional Commits](https://www.conventionalcommits.org): `type(scope): subject`. The scope names the area of the code the change touches (a package, module or component, such as `feat(worker): ...`, `fix(sdk): ...`, `docs(spec): ...`), using the scopes `git log` already uses; leave it out when the change spans several areas, and never use the task or issue id: the PR body links the issue. Tests go in the same commit as the code they test.

Before you commit:

```bash
uv run ruff check . --fix
uv run black .
uv run lint-imports
uv run pytest
```

All four must pass. Then update the context: this file, `docs/spec/` and the package READMEs, wherever your change made them wrong.

### ALWAYS DO

- Read `docs/spec/README.md` first and only the sections your task points to.
- Treat `docs/spec/` as the target application, not the code today: parts of it may not be built yet, and the code is the truth for what exists. Your issue may have been written before the spec was last updated; where they disagree, follow the spec for the design and the issue for what to build in this task. Never build spec beyond your task's scope, and never change the spec to match the code.
- Keep `docs/spec/` and package READMEs in sync with significant changes.
- Ask before refactoring more than 50 lines at once.
- Run ruff, black, lint-imports and pytest before committing.

### NEVER DO

- Never auto-commit changes without asking.
- Never modify past database migrations.
- Never suggest multi-file changes without explaining the refactoring strategy.
