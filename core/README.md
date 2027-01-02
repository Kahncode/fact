# fact-core

The shared foundation every other package imports: settings, logging, the database models and migrations, project
config, the types and contracts that cross processes, task sources, GitHub access, the artifact store and the secret
scrubber. It imports nothing of fact's other packages.

This file holds how to work on the package and the rules a change follows. How each part works is in the as-built pages,
linked below.

## Tests

```
uv run pytest core/tests
```

The tests run on SQLite. Set `FACT_TEST_DATABASE_URL` to a Postgres server URL whose user may create databases, and each
core and API database test gets a fresh database there.

A test that scans for secrets needs the pinned betterleaks installed ahead; a test never downloads it.
`scripts/setup.py` installs it with the other pinned tools, or once by hand:

```
uv run --no-project python -I scripts/install_tools.py
```

Every pinned tool is downloaded through `fact.core.release_download` (retried on a network error, a 429 or a 5xx,
checked against its SHA-256); `scripts/release_downloads.py` refuses a release download anywhere else.

## Migrations

Alembic is in `core/migrations/`, configured by `core/alembic.ini`. It takes the database from the settings. Run from
the repository root, with `FACT_DATA_DIR` pointing at a data folder of your own, never the running factory's:

```
uv run alembic -c core/alembic.ini current
uv run alembic -c core/alembic.ini revision --autogenerate -m "message"
uv run alembic -c core/alembic.ini upgrade head
```

- Never change a past migration: a schema change is a new one.
- A migration is additive, or declares `breaking = True` (`core/tests/test_migrations_additive.py` checks it). Declare
  each `sa.Column` inline in `add_column`, so the check can read it.
- `fact.core.migrate.upgrade(url)` is synchronous and starts its own event loop: never call it from a running loop.

## Conventions

### Settings

- Factory settings come only from `get_settings()`, and they are frozen.
- Clients reach the API at `settings.api_url`: never rebuild the URL from `api.host` and `api.port`.
- How a project's tasks run is project config (`.fact/`), never a factory setting. A step's harness and model are in the
  workflow's code, in neither.
- A setting only `fact runner` reads is runner-local: the API never reads it.
- Commands in config are argument lists, never strings.

### Models

- Import a new model module in `fact.core.models`, which `migrations/env.py` reads, or autogenerate does not see its
  table.
- Use only column types SQLite and Postgres both have, and `_ts` (`UTCDateTime`) for every timestamp, so it reads back
  as aware UTC on SQLite too (`tests/test_timestamp_columns.py` fails on a plain `DateTime`). Convert only outside input
  (a request parameter, a file, another tool's text), with `as_utc`.
- A new text or JSON column goes in the scrubbed or the exempt list (`scrubbed_columns.py`, `exempt_columns.py` in
  `api/src/fact/api/`).
- An unknown cost is NULL, never 0. Usage is what the harness returned or a script's `usage` events reported: only
  Codex's cost is an estimate, made in its adapter.
- How many rows an `UPDATE` or a `DELETE` changed is `changed_rows(session, statement)` (`fact.core.db`), which runs it;
  the caller commits. `AsyncSession.execute` is typed to return a `Result`, which has no `rowcount`.
- A rollback expires every row the session holds, and reading an expired one raises `MissingGreenlet`. Roll back with
  `roll_back(session, *keep)` (`fact.core.db`) when a row loaded before is read after: it reads `keep` again.

### Types and payloads

- The models that cross the Temporal boundary (`fact.core.types`, the `*_inputs` modules) are frozen and hold artifact
  references, never logs, transcripts or diffs.
- A summary is at most 2048 bytes: cut a step's with `limit_text`, which keeps characters whole. `RunResult` cuts its
  own.
- What a step or an agent is given is never cut silently: use `cut_text`, whose notice the reader sees. Untrusted text
  goes into a prompt through `untrusted_block`, cut by its `max_bytes`, never afterwards.

### The docs for agents

fact's docs for a person's own coding agent (`docs/spec/site.md`, Docs) are Markdown files in
`src/fact/core/agent_docs_pages/`, which the API serves and the site publishes. Never edit one there: `uv run python
scripts/agent_docs.py` writes them all, and its `--check` fails in CI while one is stale.

- `fact.core.agent_docs.AgentPage` is the one list of the pages. To add one: a value there, its source of the same name
  in `scripts/agent_docs_sources/`, a link to it in `index.md` there, then the script, `scripts/openapi_snapshot.py` and
  `pnpm gen:api`, which give the UI's prompts its name.
- A page is about a domain, never about a use: a prompt links the pages it needs, and only through `AgentPage`.
- What code decides is filled in by the script (a `$name` in a source), never typed: the authoring rules
  (`builtin/.fact/prompts/shared/authoring_*.md`), the schemas, the SDK, the API's routes, the check's command. A
  literal `$` in a source is `$$`.
- An example is `scripts/agent_docs_sources/examples/<name>/`: an `example.md` with its `title`, and a whole `.fact/`,
  which must pass `fact-check`.
- A link between pages is relative, so the same file works on a factory and on sofact.dev.

### Activity contract

- Queue and activity names are in `fact.core.activity_contract`. Workflow code calls activities by name, and the API and
  the CLI call a workflow's handlers by the names in `fact.core.gates`, so neither imports the package that implements
  them.
- Every activity has an `ActivitySpec` in `ACTIVITY_SPECS`: its zone (`control` or `workspace`), maximum duration,
  retries and cancellation. The worker refuses to register one without.
- `fact.sdk.activities.call_activity` is the only `workflow.execute_activity` in `fact.sdk`, and a step passes at most
  its own `max_duration`.
- An activity with an effect outside its run (a push, a pull request, a comment, a label, a merge, a notification, the
  handoff note, filing tasks) declares `external=True`, so a dry run never calls it.
  `core/tests/test_activity_specs_external.py` fails on a new one until it is placed on one side.
- The harness and step protocols (`fact.core.harness_protocol`, `fact.core.step_protocol`) are part of the published SDK
  snapshot.

### Pure modules

- Functions in `fact.core.scheduler` are pure: the API gives them what it read.
- `fact.core.holds` does no I/O, so workflow code may import it.

### Task sources

- Reach a project's tasks through `source_for(project_config, settings, app=...)`, and parse keys and branch names with
  `parse_key` and `branch_name`.
- Use one `GitHubIssuesSource` per request or start: it caches what it read.
- Find issues fact created through listings, never the search API, which lags.
- A write-back that comments carries a marker, so a retry never posts twice.

### Logging and HTTP

- Call `configure_logging` once at process start, get loggers with `get_logger`, and wrap run and step work in
  `bind_run`.
- Calls to the API go through the retrying clients (`fact.worker.client.api_http`, `fact.cli.api_client.make_client`),
  so an API restart fails nothing.
- The worker and the CLI build the API's URLs with `fact.core.api_paths` (`api_path`, `API_PREFIX`), never a written-out
  `/api/v1`.

### GitHub

- Use one `GitHubApp` per process, from `shared_app(settings)`. Only the API and the foreman hold its key.
- Ask for a token limited to the repositories it is for, and talk to GitHub through `github_client`, which scrubs every
  write.
- A polling loop shares one `ETagCache` across its clients.
- Read a REST list with `fact.core.github.pages.pages`, never a loop or a single page of your own: it returns every item
  or raises.
- `sync_labels` never deletes a label.
- Never log or print a token.

### Secrets

- Text is scrubbed when it is written, never when it is read, and a scan that fails writes nothing.
- A scan never loads a repository's betterleaks configuration and never validates a finding with a vendor (no `-v`,
  `--validate`, `-a` or `--analyze`; `fact.core.betterleaks_scan` holds the flags and the environment of every scan).

### Files

- A file another process reads is written with `fact.core.atomic_files.write_whole`, never in place or through a
  temporary file of your own; one that holds a secret with `private=True`.

### Processes

- Whether a process is alive is `fact.core.process_records.process_alive`, and nothing else.

## Where each part is described

| Part | Page |
| --- | --- |
| Settings, project config, `extends`, workflow and schedule files | [configuration](../docs/as-built/configuration.md) |
| Engine, tables, key fields, migrations | [database](../docs/as-built/database.md) |
| Logging, request ids, error reports, monitors | [observability](../docs/as-built/observability.md) |
| Artifact store, presigned URLs | [artifacts and streams](../docs/as-built/artifacts-and-streams.md) |
| Scrubber, betterleaks | [secrets](../docs/as-built/secrets.md) |
| GitHub App, client, labels, checks | [GitHub](../docs/as-built/github.md) |
| Task sources and write-backs | [task sources](../docs/as-built/task-sources.md) |
| Scheduler contract, holds | [scheduler](../docs/as-built/scheduler.md), [task holds](../docs/as-built/task-holds.md) |
| Pool pauses, capacity | [runner pools](../docs/as-built/runner-pools.md) |
| Activity contract, step protocol | [workflows](../docs/as-built/workflows.md) |
| Harness protocol, live sessions | [harnesses](../docs/as-built/harnesses.md) |
| Gates, status and steering | [gates and notifications](../docs/as-built/gates-and-notifications.md) |
| Experiments, scorers, benchmarks | [experiments and benchmarks](../docs/as-built/experiments-and-benchmarks.md), [benchmarks](../docs/as-built/benchmarks.md) |
| HTTP retry, process liveness, package boundaries | [as-built overview](../docs/as-built/README.md) |
