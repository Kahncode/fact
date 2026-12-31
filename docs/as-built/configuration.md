# Configuration

The two sets of configuration fact reads: the factory's settings, which describe a machine and its processes, and a project's config, which lives in its repository and says how its tasks run. The project registry is neither: it is data in the database ([projects](projects.md)).

Nothing is ever in both sets. Step limits, runner pools and routing are project config; a step's harness and model are in the workflow's code, never in a file.

## Factory settings

Every process reads its settings once through `fact.core.settings.get_settings()`. The object is frozen. `override_settings_class()` lets an app load its own subclass, once, before the first use.

### Where a value comes from

From lowest to highest priority:

1. the defaults in code
2. `fact.yaml`
3. `fact.<env>.yaml`
4. `.env`
5. `FACT_*` environment variables, with `__` for nesting (`FACT_CONCURRENCY__MAX_FAILED_RUNS`)

`FACT_ENV` (`local`, `test`, `dev`, `production`) picks the overlay file and defaults to `local`. The hosted factory's overlay is `fact.production.yaml`.

The `local` overlay, `fact.local.yaml`, is git-ignored: it holds what is one machine's own, its runner's pools, slots and harnesses, and any setting its owner overrides. `fact runner join --dev` and `configure --dev` write its `runner` section, and no command writes `fact.yaml`, which holds only the defaults every factory shares. A pin has its own copy ([pinning](factory-cli.md#pinning-the-factory)).

`FACT_CONFIG` names another `fact.yaml`. The overlay and `.env` are read from the same folder, whichever file is used. Tests unset it, so they always read the checkout's own file.

Without `FACT_CONFIG`, the file is the repository root's when fact runs from a checkout, and the runner home's when it was installed ([runners](runners.md)).

`${NAME}` in YAML expands from the environment variable, else from the contents of the file at that path (a mounted secret). A reference that resolves to neither is left as written.

A duration whose key names no unit is a number of seconds or ISO 8601 (`PT2H`).

A section of the settings refuses an unknown key. An unknown top-level key is ignored, since `.env` also carries variables that are not settings.

Secrets are settings too and come from `.env` or the environment, never from a YAML file in git.

### Top-level settings

| Key | Meaning |
| --- | --- |
| `env` | The environment. `local`, `test` and `dev` are dev environments, where local sign-in and the scheduler switch exist. |
| `log_level`, `log_gcp` | See [observability](observability.md). |
| `data_dir` | The [data folder](README.md#the-data-folder). |
| `database_url` | The factory database on Postgres, a secret; unset, SQLite ([database](database.md)). |
| `commit_author_name`, `commit_author_email` | The commit identity where no GitHub App gives one. |
| `github_app_id`, `github_app_private_key_path`, `github_app_private_key`, `github_api_url` | The GitHub App ([GitHub](github.md)). |
| `github_webhooks`, `github_webhook_secret` | Whether deliveries are accepted, and the secret signing them. |
| `session_secret` | Signs the UI's session cookie outside dev, derives the key pair that signs what [devices](gates-and-notifications.md#on-a-device) are sent, and derives the [tokens of chats](chat-access.md#a-chats-token). |
| `service_token` | The credential of the hosted foreman. |
| `temporal_jwt_key` | The RSA key the API signs runners' Temporal JWTs with; unset, it issues none. |
| `projects` | Deprecated: imported once into the registry at the API's start, in a dev environment only. The committed `fact.yaml` lists none. |

### Sections

| Section | Values and defaults |
| --- | --- |
| `temporal` | `address` (`localhost:7233`), `namespace` (`default`, the one a process connects with, where nothing of fact's runs), `ui_url`, `retention_days` 30. For a remote runner: `tls`, `ca_cert`, `server_name`, `jwt`. For the API: `jwt_lifetime` 10 min, and `public`, the frontend it tells installed runners to connect to. |
| `ui` | `url`, the UI's public origin. Every run link fact writes outside itself is `<url>/projects/<project>/runs/<run>`; without it there is no link. |
| `api` | `host`, `port`, `url`, `anonymous_stream_limit` 100. |
| `concurrency` | `max_failed_runs` 3: failed runs in a row before the scheduler stops retrying a task. |
| `task_sync` | a first sync retried after `first_sync_retry_seconds` 30, doubled each failure up to `first_sync_retry_max_seconds` 1800, `rate_floor` 500. |
| `foreman` | a pass over each project every `interval_seconds` 3600, give or take a share `interval_jitter` 0.08 of it, of at most `max_seconds` 600, `passes_at_once` 3, what is due looked for every `look_seconds` 5; under `fact dev`, a pass every `dev_interval_seconds` 600 of at most `dev_max_seconds` 60. |
| `interactive` | `idle_stop` 30 min: a planning session without a message that long ends, keeping its draft. |
| `access` | `ttl` 15 min and `max_age` 6 h of a stored project role ([auth](auth.md)). |
| `worker` | `keep_awake` true, `config_poll_seconds` 30, `config_fallback_seconds` 300. |
| `upgrade` | `repository`, `poll_seconds` 60, `drain_limit` 24 h, `stop_limit` 10 min, `deploy_environment` `production`, the GitHub environment whose deploy job may prepare a breaking upgrade ([upgrades](upgrades.md)). |
| `artifact_store` | `s3` (`endpoint_url`, `region`, `bucket`, `access_key_id`, `secret_access_key`) and `presign_seconds` 900. Without `s3`, the local folder. |
| `github_runners` | `audience` `fact`, what a job's OIDC token must carry. |
| `supabase` | `url`, `audience`, `publishable_key` of the hosted sign-in, and `secret_key`, with which an invitation creates the account ([auth](auth.md#invitations)). |
| `email` | `resend_api_key` and `sender` (`fact <no-reply@sofact.dev>`) of the email fact sends itself, an invitation. Without the key, none. |
| `sentry`, `posthog` | Error reports and analytics; nothing is sent while they are unset ([observability](observability.md)). |
| `claude` | `reserve.five_hour` 0.10, `reserve.weekly` 0.05, `usage_source` `stream` or `login`: the share of each window of the Claude account left to the person ([usage watch](runner-pools.md#usage-watch)). |
| `codex` | `reserve.five_hour` 0.10, `reserve.weekly` 0.05, `reserve.monthly` 0.05 (the 30-day window): the same for the Codex account. |
| `runner` | `slots`: how many runs this machine takes at once, 1 by default. `pools`: the pools its runner serves, each with its token and how it runs it ([runners](runners.md)). `harnesses`: those fact ships that the machine runs (`claude-code`, `codex`, `pi`), as ticked in `fact runner join`. The committed `fact.yaml` sets none of them. |

There is no factory-wide cap on runs. A pool may state its own, `max_concurrent_runs`; without one, its runners' free slots alone limit it ([slots](scheduler.md#slots)). A pool belongs to one project.

A project's config that declares two pools of one name is refused. So are two `runner.pools` entries for one pool.

### Runner-local settings

`runner.*`, `claude.*`, `codex.*`, `worker.keep_awake` and `sentry.report_errors` are read only by `fact runner`, from the configuration of the machine it runs on. The API never reads them, so the hosted factory's values do nothing for a runner elsewhere.

How a machine runs a pool is the runner's own choice, so a project's config never reaches into another person's machine.

### The API's address

`Settings.api_url` is the base URL every client uses. It is `api.url` when set (the hosted foreman's private address, a remote runner's public one), else `http://<host>:<port>`.

A wildcard host becomes loopback there (`0.0.0.0` becomes `127.0.0.1`, `::` becomes `::1`) and an IPv6 literal is bracketed: an address the server can bind to is not one a client can call.

## Project config

A project's config is the `.fact/` folder of its home repository, versioned with its code. Every file is validated strictly: an unknown key or a bad value raises an error naming the file and the field.

| File | Holds |
| --- | --- |
| `project.yaml` | The project's settings, below. |
| `repo.yaml` | In each repository: its `setup`, `lint`, `test` and `build` commands. |
| `workflows/<name>.py`, `<name>.yaml` | A workflow's code and its stage settings. |
| `hooks/route.py` | Which workflow a task's run takes ([run start](run-start.md)). |
| `schedules/<name>.yaml` | One scheduled task per file. |
| `scorers/`, `prompts/`, `templates/`, `sandboxes/<name>/` | Scorers, prompts and their schemas, the PR body template, sandbox images. |

Commands are argument lists, never shell strings.

### project.yaml

| Key | Meaning |
| --- | --- |
| `name`, `fact` | The project's name, and the range of fact versions it works with. Both required. |
| `repositories` | At least one: `full_name`, `role`, `default_branch` (`main`), `merge_order`. |
| `task_source` | `{type: github, repo: owner/repo}`. Without one, the project has internal tasks only. |
| `pools` | The project's runner pools, all used by its runs, the highest `priority` first ([runner pools](runner-pools.md)). None declared: one pool named `local`. |
| `default_sandbox` | The sandbox of a workflow that names none, where a runner runs the pool in Docker; none set, fact's stock image, below. |
| `workflows.chat` | The workflow of every chat: New chat, New task, Plan, AI edit, a [gate's chat and a chat on results](gate-and-results-chats.md); without one those are refused. |
| `step_defaults` | Overrides of the step limits, per executor. |
| `classify` | `always_review_paths` and `review_before_merge_paths`, globs added to every change set's own rules, each once ([change sets](change-sets.md)). |
| `planning.direct_paths` | The globs of the paths a planning run may land ([planning](planning.md)). |
| `reviewers` | GitHub logins asked for a review of the PRs of a task assigned to nobody, instead of the repository's owner ([CI and review](ci-and-review.md#who-is-asked)). Empty by default. |
| `experiments`, `benchmarks` | [Experiments and benchmarks](experiments-and-benchmarks.md). |
| `extends` | The base the `.fact/` is laid over, below. |
| `budget_usd_per_day` | The project's daily budget, below. |

`budget_usd_per_day` is the project's daily budget in USD; none set, no limit ([runner pools](runner-pools.md#daily-budget)).

Path globs are matched against the whole path: `*` stays within one folder and `**` spans any number, so `*.md` is a top-level file and `docs/**` everything under `docs/`.

A pool entry is a name, a `priority` (an integer, 0 by default) and, if it needs a cap, `max_concurrent_runs`. A `github` pool must state its cap, and also has its runner workflow's file name and `job_deadline_margin` ([GitHub runners](github-runners.md)). A `runner_pool` is refused as an unknown field.

The factory keys every pool by its owner and name, `<project>/<pool>`, and writes it `<project>.<pool>` in queue and file names. No pool name holds a dot, so the last one always splits them, and two projects may each have a pool named `docker`.

`step_defaults` has a typed section per executor. `agent` takes `timeout_minutes` (60), `max_turns` (300), `max_continuations` (3, how often a session resumes past a limit; 0 never) and `permission_mode`; `shell` takes `timeout_minutes` (15). The defaults are the SDK's (`fact.sdk.step_defaults`).

Typed sections rather than a free mapping let a file set one value and keep the others' defaults.

An unset `permission_mode` follows how the runner runs the pool: `auto` on the host, `bypassPermissions` in a container, where the container is the boundary.

### default_sandbox

A project's runs on a `docker` pool run in fact's stock image unless a workflow names a sandbox or `default_sandbox` names one ([sandboxes](sandboxes.md#images)). The stock image has Ubuntu 24.04 with `git`, `git-lfs` and `build-essential`, Python 3.15 and uv, Node 22, and the CLIs of Claude Code, Codex and Pi, run as `fact` (uid 1000) in `/workspace`. Most repositories need nothing more.

A project that needs more adds `.fact/sandboxes/<name>/Dockerfile`, built on the stock image, and sets `default_sandbox: <name>`:

```dockerfile
ARG FACT_STOCK_IMAGE
FROM ${FACT_STOCK_IMAGE}
USER root
RUN apt-get update \
    && apt-get install --yes --no-install-recommends postgresql \
    && rm -rf /var/lib/apt/lists/*
USER fact
```

The runner passes its stock image's tag as `FACT_STOCK_IMAGE`, and builds the image again when the stock image's files change. A Dockerfile may start from any other image that holds what fact needs; the runner checks for it once the image is built. `fact.sdk.check` fails on a sandbox named without its folder and `Dockerfile`.

### The fact range

fact and its SDK share one semver version, the root `pyproject.toml`'s. Before 1.0 a breaking change moves the minor.

Ranges use npm's syntax without pre-releases: `~0.1`, `^0.2`, `>=0.1 <0.3`, a bare `0.1`, and `||` between alternatives.

Before 1.0 a project declares a minimum alone: onboarding's starter writes `>=` the factory's minor, as do fact's own `.fact/` folders. What a newer fact breaks shows in the check, or as a [workflow code error](run-lifecycle.md#workflow-code-errors). An upper bound a project writes still refuses.

A project whose range excludes the factory's version is not loaded: the scheduler holds its tasks and `POST /runs` answers 409. When only a newer fact satisfies the range the factory is the one to upgrade, and the refusal is the factory's problem rather than the project's ([workflow versions](workflow-versions.md)).

### extends

`extends` lays a project's `.fact/` over a base instead of copying it. `extends: stock` is fact's own `.fact/` at the factory SHA serving the project; `extends: {repo, ref, path}` is any repository at a branch, tag or SHA, with `path` defaulting to `.fact`. Why: [Projects extend a base](../adr/2026-12-13-projects-extend-a-base.md).

A base gives `workflows/`, `scorers/`, `hooks/`, `prompts/` and `templates/`. A project file at a base file's path replaces it whole. `project.yaml`, `repo.yaml`, `schedules/` and `sandboxes/` are only ever the project's.

A base that itself names a base is refused: there is one level.

The config version of a project with a base hashes both trees, so either one moving makes a new version. How bases are fetched and loaded is in [workflow versions](workflow-versions.md).

### Workflow files

`workflows/<name>.yaml` sets, per stage id, `prompt` (replacing the prompt the code names) and `max_fixes` (the fix limit; on `wait_for_ci`, the change set's CI fixes). What it leaves out falls through to the code. A file starting with `_` is skipped.

The stage settings and `step_defaults` travel in the run's input, so workflow code reads no config and a run keeps what it started with.

### Schedule files

`schedules/<name>.yaml` is one scheduled task, named by the file. It has a `title`, a 5-field `cron` read in UTC, the `workflow` to run, and exactly one of `prompt` (a file of `prompts/`) or `body`.

`priority` (`high`), `type` (`chore`) and `complexity` (`standard`) are optional. The default is high because people rely on a scheduled task coming at its time. Firing is in [internal tasks](internal-tasks.md).
