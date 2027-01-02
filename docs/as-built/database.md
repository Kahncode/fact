# Database

The factory database: how fact connects to it, what each table is for, the fields whose meaning is not obvious, and how
migrations work.

fact uses the plain SQLAlchemy 2 async ORM on SQLite locally and on Postgres when `database_url` is set (hosted,
Supabase through its pooler in session mode). The migrations run on both. On Postgres they create the `pg_trgm`
extension when the database lacks it, so their role must be allowed to. The API, the foreman and `fact cleanup` open it;
workers report through the API.

## Engine

`fact.core.db` builds every URL with SQLAlchemy's `URL` objects, so a data folder holding `?`, `#` or `%` stays a path.
A Postgres URL always gets the asyncpg driver.

On SQLite each connection sets `foreign_keys=ON` and `journal_mode=WAL`. Foreign keys are therefore enforced on both
databases.

On Postgres the engine checks a pooled connection before using it, because the pooler closes idle ones and the request
would fail instead.

The engine opens at most 10 connections (5 kept, 5 more under load). Supabase's pooler in session mode gives the whole
factory 15 and refuses the next one (`EMAXCONNSESSION`), so an API allowed all 15 failed requests whenever the foreman
ran beside it.

Names starting with `_` (the system's) sort first on both databases through `byte_order`: Postgres otherwise follows the
database's collation, which in some locales skips punctuation.

## Conventions

Only types both databases have are used: strings, text, integers, floats, `Numeric(12, 6)` for USD, JSON, dates and
timestamps.

Timestamps are aware UTC. The models' shared `UTCDateTime` column reads them back so, because SQLite drops the zone.

Enums are stored as plain strings with no database check (`core/src/fact/core/enums.py`), so a value the code retires
stays on old rows. The API's answers give most of them as enums, and fail on a stored value outside its enum: before
retiring a value, read [The published API](api.md#the-published-api).

Runs and steps have random hex ids; most other tables have integer ids. Constraints follow a naming convention, which
keeps migrations predictable on both databases.

Business logic is in Python: there are no triggers and no stored procedures.

## Tables

### Projects and people

| Table | Holds |
| --- | --- |
| `organizations` | The owners of projects: one row, `default`, which the API ensures at start. |
| `projects` | The project registry: a project exists when it has a row. |
| `repositories` | A project's repositories, unique by project and name. |
| `users` | One row per person who signed in, plus `local` for the local sign-in. |
| `project_access` | A person's role on a project, read from GitHub. Every access check reads this row, never GitHub. |
| `audit_log` | One row per action a person took, never updated. The service and runners record none. |
| `pool_audit_log` | One row per pause fact itself set on a runner pool, never updated. |
| `sign_in_codes`, `pool_tokens`, `run_tokens` | Credentials, stored only as hashes ([runner credentials](runner-access.md)). |
| `api_tokens` | A person's API tokens, stored only as hashes; a revoked one is kept ([API tokens](auth.md#api-tokens)). One with a `run_id` is [a chat's](chat-access.md#a-chats-token). |
| `chat_requests` | What a chat's agent asked its person or did in fact, one row per call, with the exact call and fact's words for it ([what a chat's agent may do](chat-access.md#what-a-chats-agent-may-do)). |
| `chat_grants` | What a person allowed for one chat: an action, another project, or everything. Turning Allow all actions off deletes its row, and the audit log keeps both. |
| `chat_writers` | Who sent a message in a chat's run, one row per run and person; who started it is on the run. Their tokens are those its runner may ask for ([a chat's token](runner-access.md#a-chats-token)). |

### Runs

| Table | Holds |
| --- | --- |
| `runs` | One workflow execution for one task. |
| `steps` | One row per step attempt, unique by run, stage and attempt. |
| `run_outputs` | What a run produced, one row per run and `key`, updated as it changes. |
| `run_scores` | Named numbers about a run, one per run, name, scorer and scorer version. A changed scorer starts a new series. |
| `run_exposures` | That a run reached an experiment's branch: its arm and the stage. The first one is kept. |
| `task_messages` | The task's conversation, one row per run and `key`, so a retried record adds none. On Postgres its text has a trigram index, for the search of [Chats' History](chat-history.md#the-search). |
| `chat_uploads` | The files attached to a chat's message before it is sent, each its uploader's ([Files a person attaches](interactive-sessions.md#files-a-person-attaches)). |
| `pending_instructions` | What a person said for a task's next run; that run's start takes the rows by setting `run_id`. |
| `chat_reads` | When each person last opened a chat. |
| `notifications` | What a person should look at. |
| `push_devices` | The browsers people are notified on: each one's push subscription, and what it was last sent ([On a device](gates-and-notifications.md#on-a-device)). |
| `push_checks` | When to look again at what waits on whom. A check done is deleted. |
| `open_views` | What each open tab shows, in which browser and when it was last used, by its last word. |
| `last_uses` | The browser each person last used fact in, whose device is notified first. |
| `lost_runs` | Runs open here whose workflow is gone from Temporal, the run started instead, if any, and why none was. A lost run is restarted at most once. |
| `github_dispatches` | The GitHub Actions run fact dispatched for a run. |
| `day_summaries`, `project_days` | What Insights stored of a project's past days, per workflow version and per day ([day summaries](insights.md#day-summaries)). Copies of what the runs say, never history: a row can be deleted, and is computed again when read. |

### Tasks

| Table | Holds |
| --- | --- |
| `tasks` | The task mirror: a cache of the tracker, and the truth for internal tasks ([task mirror](task-mirror.md)). |
| `task_links` | What each mirrored task names: its parent, sub-issues, blockers and `Depends on`, indexed both ways. |
| `tasks_to_read` | The [to-read list](task-mirror.md#the-to-read-list): the issues to read again from the tracker, one row each. |
| `task_cursors` | The sync's place in each task repository: its changes and its daily comparison. |
| `scorers` | A project's scorers as its runner last reported them, with their version, Score past runs ranges and how far each `sample` was applied ([waiting runs](experiments-and-benchmarks.md#waiting-runs)). |
| `scoring_run_targets` | The runs each scoring run was given, a row each (`runs.scores_runs` holds the same list): how often a scorer was given a run is counted from them. |
| `analysis_requests` | The analyses asked for whose runs are scored first, of an experiment or, with `comparison_id`, a comparison: the scorers, who asked and when, and the analysis run once it started. Each has at most one waiting ([Analysis](experiments-and-benchmarks.md#analysis)). |
| `benchmark_tasks`, `benchmark_points`, `benchmark_runs`, `benchmark_fills`, `benchmark_states` | [Benchmarks](benchmarks.md). |
| `comparisons`, `comparison_tasks` | [Comparisons](benchmarks.md#comparisons): the setups each compares (`variants` and `pools`, side by side) and which is the `reference`, how it ended, and the tasks left out with why. Their runs are not listed: they are found through what they ran. |

### The factory's own state

| Table | Holds |
| --- | --- |
| `scheduler_switch` | Dev only: whether `start_next` starts new work. No row means on. |
| `factory_halt` | The kill switch: while its one row exists, nothing new starts. |
| `pool_locks`, `pool_requests` | Serialize `start_next` per project, below: their `pool` column holds the project's name. |
| `pool_grants` | When each pool was last given a run, which orders pools of equal priority ([scheduler](scheduler.md#choosing-the-pool)). |
| `pool_pauses` | One pause per runner pool, with its end, its reason, who set it, and the file and line of the workflow code error it is for, if any, with the home commit that holds the file when the home does. |
| `version_needs` | The harnesses each version's workflows and scorers need, one row per project and build id, fact's built-in workflows' included ([scheduler](scheduler.md#which-harnesses-a-run-needs)). |
| `runner_heartbeats` | What each runner last advertised, per pool and machine. |
| `factory_versions` | The versions the API ran, and when each stopped being current. |
| `upgrade_restarts` | The runs an upgrade stopped, so their tasks start again even after a crash part way. |
| `breaking_upgrades` | The breaking upgrades hosted deploys prepared: while one is open, for an hour at most, nothing new starts ([upgrades](upgrades.md#a-breaking-hosted-deploy)). |
| `branch_checks` | Each repository's default branch head and whether its checks failed. |
| `prepared_sessions` | A chat's session prepared before its first message, one per person and project: its reserved run id, taken by that message's run ([Prepared sessions](prepared-sessions.md#prepared-sessions)). |
| `reported_commands` | The commands (skills, `/compact`) each repository's sessions last reported, per harness: a chat's command menu. |
| `webhook_deliveries` | The ids of the webhook deliveries received. |
| `sync_leases` | The to-read list's leases, one row per repository read ([task mirror](task-mirror.md#the-to-read-list)), and when the foreman's [daily work](task-mirror.md#the-foreman) last ran. |
| `usage_gate` | Retired: nothing reads or writes it, and it stays until a breaking migration drops it. |

The factory stores no usage window and no harness credential: both belong to the runner that holds the account.

## Key fields

### Project

- `status`: `onboarding` (a name and a home, nothing loaded or scheduled) or `active`.
- `paused`: fact starts nothing in it by itself ([projects](projects.md#pausing-a-project)); runs under way continue and
  Run now still works. With no run open the project is quiet, which is never stored
  ([scheduler](scheduler.md#a-quiet-project)).
- `paused_at`: when it was paused, null while it is not. A resume reads from it which scheduled tasks missed a fire
  ([internal tasks](internal-tasks.md#a-paused-project)).
- `caught_up_at`: when it was last caught up from GitHub while quiet.
- `sync_due_at` (indexed), `sync_started_at`: when its next pass is due, and when its last one started ([task
  mirror](task-mirror.md#the-foreman)).
- `sync_holder`, `sync_expires_at`: the pass that holds it, and when that hold ends unless renewed.
- `task_repo`: its task repository as its config last named it, empty when its tasks are fact's own, null while its
  config was never read.
- `left_out_at`: when a runner was first told to stop serving it, as it was quiet; null once one serves it again ([run
  start](run-start.md#a-start-in-a-quiet-project)).
- `visibility`: `private` or `public`, set by an admin through the API, never from `.fact/`.
- `path`: unused, and kept because dropping a column is a breaking migration.
- `home_pushed_sha`, `base_pushed_sha`: the heads GitHub's webhooks recorded for the home and the base
  ([GitHub](github.md)).
- `chat_choices`: the choices its chats offer, as its last loaded version declares them ([interactive
  sessions](interactive-sessions.md#choices)).
- `choices_missing`: unused, and kept because dropping a column is a breaking migration.
- `onboarding_choices`: New project's choices, which the starter `project.yaml` is written from
  ([onboarding](onboarding.md)).
- `internal`: every project of a development environment, none elsewhere, set at registration and at every API start
  ([auth](auth.md#organizations)).

A project's Temporal namespace is not stored: it derives from the name.

### Repository

- `role`: what the repository is in the project, such as backend or web.
- `merge_order`: the order its pull requests merge in.
- `confirmed_by`, `confirmed_at`: the GitHub admin who confirmed it. Only a confirmed repository gets a run's tokens.

### Run

- `workflow_id`: the Temporal workflow's id, unique.
- `built_in`: the run's workflow is one of fact's [built-in workflows](builtin-workflows.md) (an analysis). Never
  scored, in an experiment or benchmarked.
- `trigger`: `manual`, `scheduler`, `plan`, `restart`, `score` or `benchmark`. A manual start resets the scheduler's
  failure count; a restart does not.
- `started_by`, `started_by_user`: `person` or `scheduler` (the factory itself, a restart included), and which person.
- `worker_version`, `home_sha`, `fact_version`, `config_version`: the version that ran it, down to the tree hash of its
  `.fact/`.
- `manifest`: the stage graph of that version, so an old run still draws its own graph.
- `manifest_shape`: the hash of the manifest's shape, set with it, so SQL can group a workflow's runs by version and
  pick one version's ([insights](insights.md#versions)). Null without a manifest, and for a run recorded before the
  column existed: such a run counts in no version, nor do its moves.
- `end`: which stage ended the run and why: the stage, the attempt, the limit and the cause. The framework sets it when
  one of its loops, a folded step that did not pass or an error of the workflow's code ended the run ([how a run
  ends](run-lifecycle.md)).
- `pool`: the pool of the slot it holds, or held last; NULL until the first grant of a run that started without a slot:
  a restart, or a person's start [no pool has the harnesses for](scheduler.md#which-harnesses-a-run-needs) or [kept to a
  pool](scheduler.md#a-run-kept-to-a-pool) that takes none.
- `kept_pool`: the one pool it may run on, for its whole life; null for any of its project's ([a run kept to a
  pool](scheduler.md#a-run-kept-to-a-pool)).
- `choice`: the choice a chat's run started on, whose harness its pool must have; NULL when its step offers none.
- `holds_slot`, `wants_slot_at`: whether it holds one of its pool's slots, and since when it has asked for one
  ([scheduler](scheduler.md)).
- `experiments`: the variants assigned at its start; empty when it got only defaults.
- `forced_experiment`, `forced_variant`: the variant forced on it by a
  [comparison](benchmarks.md#comparisons) or [Run on a
  task](experiments-and-benchmarks.md#run-on-a-task); null when its start forced none. No analysis counts a forced run,
  and fact's restarts force it again.
- `machine_seconds`, `human_wait_seconds`, `human_touches`, the tokens and `cost_usd`: its totals. `cost_unknown_steps`
  counts the steps that ran a model and whose cost is unknown.
- `dry`, `scores_runs`: a dry run, and the runs a scoring run scores.
- `waiting_start`: what a person's start asked while no runner serves its project yet; null once it started ([run
  start](run-start.md#a-start-in-a-quiet-project)).
- `files_deleted_at`: when the hosted factory deleted its files; null while they are there. `handoff_kept` is unused:
  dropping it would be a breaking migration.
- `handoff_note`: the note it left its task's next run at its end ([handoff note](run-lifecycle.md#handoff-note)); null
  when it left none. Deferred, so a query names it to read it.
- `task_id`: its task's mirror row. The foreign key keeps that row for as long as the run exists.

### Step

- `executor`: `agent`, `shell`, `github`, `gate` or `notify`.
- `name`: tells apart the steps of one stage, such as the check `lint` or the prompt `fix_checks`. A check of a run with
  several repositories also names its repository.
- `pool`, `machine_id`: the pool and the machine it ran on, NULL for a step that ran on no runner, such as a gate.
- `wait_seconds`: time spent waiting for a person, kept apart from machine time.
- `tokens_in`: every prompt token, fresh input plus cache. `cache_read_tokens` and `cache_write_tokens` are parts of it,
  not additions.
- `cost_usd`: what the harness or the script reported, for Codex an estimate nothing marks as one, and NULL when
  unknown, never 0. Why: [a cost no harness reports is
  estimated](../adr/2026-12-27-a-cost-no-harness-reports-is-estimated-from-a-price-table.md).
- `usage_partial`: the session was cut short, so its tokens are those of the messages received.
- `turns`, `peak_context_tokens`: an agent session's model calls and the input of its largest turn; NULL for a step
  without one.
- `provider`: who serves `model`, when the step's harness value names one (`pi()` does); NULL otherwise.
- `harness_version`, `served_model`: what really ran behind `harness` and `model`, as the harness reported it; NULL when
  it reported none. `served_model` is the main model that answered: the most calls, the latest on a tie. Claude Code and
  Codex report the last model their session named. A script step that called a model has one too, without a harness.
- `served_models`: each model that answered, the main one first, with its calls, tokens and cost
  (`fact.core.served_models.ServedModel`). They add up to the step's. NULL when the harness does not tell them apart, as
  Claude Code and Codex.
- `inputs`: what the attempt received, recorded at its start. `instructions`: each instruction a person gave that its
  session got.
- `log_ref`, `transcript_ref`, `changes_ref`: artifact keys ([artifacts and streams](artifacts-and-streams.md)).

### Output

- `key`: unique within the run, such as `change_set`.
- `output_type`: a change set, a deployment, tasks, a proposal, a project, a saved session, a dry run's result, scores,
  a report, a session's last action or the ending a person took in a [chat on
  results](gate-and-results-chats.md#the-endings-of-a-chat-on-results).
- `state`, `pushed`, `url`, `data`: a change set's state is `open`, `merged` or `closed`, and its pull requests are in
  `data`.

### Notification

- `notification_type`, `severity`: each type has a default severity its sender may override.
- `dedupe_key`: unique, so one notification exists per run state however often it is sent.
- `held_reason`, `review_reasons`: why a `task_held` holds its task and why a `prs_ready` needs a review, apart from the
  text; empty on the others, and when the sender gave none.
- `run_id`, `project_id`, `task_key`: what it is about; each may be empty.
- `step_id`: the step a `secret_scrubbed` came from; empty on the others, and when it came from no step with a row.
- `read_at`, `resolved_at`: a person saw it, and what it asked for no longer applies ([gates and
  notifications](gates-and-notifications.md)).

### Audit entry

- `actor`: the person's user id. `via`: `factory_admin` when a factory admin acted on a project they have no role on.
- `project_id`: empty for a factory-wide action and for a project's own deletion, whose name is then in `subject`.

### Pool audit entry

- `pool`: the pool paused, `<project>/<pool>`. `run_id`: the run whose step raised the error.
- `detail`: the machine, the step and the reason, never a secret's value.

Why a table of its own: `audit_log.actor` is a person and never empty, and making it nullable would be a breaking
migration.

### Runner heartbeat

- `shared`, `stopped`: whether other pools share its slots, and whether it said it stopped.
- `slots`, `free`, `taken`: what it advertised, and the starts given to it since, so capacity is `free - taken` until
  the next heartbeat.
- `hold`: why it advertises no free slot, such as Docker being down.
- `serving_state`: `loading`, `failed` or `stopped` when the hold is that the pool's project does not run on it, else
  NULL.
- `harness_sign_ins`: by harness the machine runs, `subscription`, `api key` or `missing`, never a value.
- `secrets_missing`: the names of the secrets its project's harness values need and the machine lacks.
- `missing_secrets`: unused, and kept because dropping a column is a breaking migration.

## History is kept

Foreign keys from runs and their records refuse the deletion of what they point to. A task its source no longer has is
deleted only when no run references it; otherwise the row stays, closed. Only deleting a project removes its history,
runs first. Why: [History is never unlinked or deleted](../adr/2026-12-02-history-is-never-unlinked-or-deleted.md).

## Concurrency on Postgres

Every writer of a run's steps locks the run's row first (`lock_run`), then recomputes the totals in one `UPDATE`.

The lock is needed because of READ COMMITTED: an `UPDATE` that waited on another writer keeps the snapshot its
subqueries already had, so the single statement alone could miss the other writer's step.

`start_next` runs once at a time per project. On Postgres the holder keeps a transaction-level advisory lock open; on
SQLite it holds a lease row with an expiry.

An advisory lock goes with its connection, so a holder that died lets go at once and needs no expiry.

A call that finds the project held leaves a request and returns: a `pool_requests` row on Postgres, the lease's `again`
flag on SQLite. On Postgres the holder looks for one before letting go and once more after its commit, so no call is
lost. An advisory lock cannot carry a flag, hence the separate table.

A task's start takes a lock of its own around its check for an active run and its insert ([the run
row](run-start.md#the-run-row)): an advisory lock keyed by the project and the task on Postgres, the one write lock on
SQLite.

## Migrations

Migrations are Alembic revisions in `core/migrations/versions/`. The URL comes from the settings, and a missing data
folder is created. The commands are in `core/README.md`.

The API upgrades the database at start. Hosted, `python -m fact.core.migrate` also runs before the API's deploy, so a
deploy whose migration fails never starts.

Migrations are additive, because two worker generations share one database during an upgrade. One that drops, renames or
alters, adds a constraint to an existing table, or adds a NOT NULL column without a server default is breaking and
declares `breaking = True`.

`fact.core.migration_rules` reads migrations as source, without importing them, so the CLI can also read another
version's. A breaking one between two versions makes the upgrade stop every open run and start the tasks again
([upgrades](upgrades.md)).

`API_COMPAT` (`core/src/fact/core/api_compat.py`) is the same flag for the API: a change after which the API refuses an
older generation's worker adds 1 to it, and an upgrade across two values is breaking too. A version without it counts
as 1.

## Tests on Postgres

The tests run on SQLite. With `FACT_TEST_DATABASE_URL` naming a Postgres server, each core and API database test gets a
database of its own there, dropped afterwards, as in CI's `postgres` job (3 shards, `testing/shard.py`). CI's server
runs without disk syncs (`POSTGRES_INITDB_ARGS` in `ci.yaml`), because each dropped database forces a checkpoint and
only a crash of the machine would lose these throwaway databases.

API tests get a copy of a database migrated once per session: copying a template is much faster than migrating each
time. Tests of one engine's own mechanics run only on that engine.
