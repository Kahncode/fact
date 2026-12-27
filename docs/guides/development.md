# Development

How to set up fact for development, its repository layout, its stack and its version number. The rules every change follows are in [`AGENTS.md`](../../AGENTS.md), every command is in [Commands](commands.md), and running fact on its own tasks is in [Dogfooding](dogfooding.md).

## Prerequisites

| Tool | For |
| --- | --- |
| Python 3.15 and uv | Everything |
| git LFS | The assets are in LFS: `fact use` needs it; an installed runner does not |
| Node.js 22 or later and pnpm | `fact dev` always runs the UI and `fact use` builds it |
| The Temporal CLI (`temporal`) on PATH | `fact dev` |
| Docker Desktop (Linux containers), running | `fact dev`'s runner runs `docker` pools in containers |

`corepack enable` installs the pnpm version `web/package.json` pins. Node.js 25 and later no longer bundle corepack: run `npm install -g corepack` first.

Without Docker the runner holds its `docker` pools (no free slot, one `machine` refusal in the Inbox) until Docker answers.

## Set up

```
uv run python scripts/setup.py
```

It runs `uv sync`, installs the git hooks and the web UI's dependencies, and puts the pinned betterleaks, Temporal CLI and Temporal time-skipping test server the tests use in `~/.fact/tools/` (`scripts/install_tools.py`, through the shared downloader `fact.core.release_download`, as CI's install step does: [Dependencies](dependencies.md)). Each step is also a command of its own ([Commands](commands.md#install)).

Copy `.env.example` to `.env` for local secrets. `.env` is git-ignored: secrets live only there.

Set `CLAUDE_CODE_OAUTH_TOKEN` in `.env`, made once with `claude setup-token`. `claude_code()` signs in with it, or with `ANTHROPIC_API_KEY` when it is not set, and the runner gives it to the agent sessions alone. A step that needs a secret its runner lacks pauses the pool until you resume it.

`fact dev` starts its runner once it has a pool to serve, and says so until then. A runner serves a pool only with its pool token. For fact's own project, whose pool `docker` is declared under `pools` in `.fact/project.yaml` (key `fact/docker`), once the project is registered:

1. Make a token of `fact/docker` in fact's Settings, Runners.
2. Put it in `.env` as `FACT_POOL_TOKEN_1`.
3. Add the pool to `runner.pools` in `fact.yaml`: `{pool: fact/docker, type: docker, token_env: FACT_POOL_TOKEN_1}`.

The runner starts within seconds, with no restart of `fact dev`. Without one, nothing runs: no task, no scheduled task, no AI edit.

## GitHub App for development

fact reaches GitHub through a GitHub App, a local factory too. Create one under **Settings > Developer settings > GitHub Apps**; what fact needs and why is in [GitHub](../spec/github.md).

| Setting | Value |
| --- | --- |
| Homepage URL | `https://github.com/Kahncode/fact` |
| Callback URL | `http://localhost:8000/github/callback`, a placeholder GitHub requires and fact does not use |
| OAuth during installation, device flow | Off |
| Post installation, Setup URL | `http://localhost:5173/github/installed`, or the dev server's actual port. GitHub sends the person there after an install, and fact takes them back to the page they left |
| Post installation, Redirect on update | On: adding a repository to an account that already has the App is an *update*, and without it fact's **Install the GitHub App on it** link would leave the person on GitHub |
| Webhook | Off: a local factory polls the same events. To receive deliveries, forward them through a smee.io channel |
| Contents, Pull requests, Issues | Read and write |
| Workflows | Read and write: agents may change any file, `.github/workflows/` included |
| Checks, Commit statuses | Read-only |
| Actions | Read and write: failed jobs' logs, re-running the jobs a CI fix found failed outside the change, and dispatching a `github` pool's runner ([GitHub runner setup](github-runner-setup.md)). Read-only works, but a person then re-runs those jobs |
| Metadata | Read-only (mandatory) |
| Every other permission, `Administration` included | No access |
| Installable by | Only this account |

Subscribe it to: Issues, Issue comment, Label, Sub issues, Issue dependencies, Pull request, Pull request review, Pull request review comment, Pull request review thread, Check run, Check suite, Status, Workflow run, Push. They are delivered once the webhook is on.

Then generate a private key, keep it outside any repository, and install the App on selected repositories only.

Set `FACT_GITHUB_APP_ID` (the App ID or the Client ID; GitHub accepts either) and `FACT_GITHUB_APP_PRIVATE_KEY_PATH` in `.env`. A relative path resolves from the folder holding `fact.yaml`.

Check the result in a project's Settings tab, **Repository setup**. The hosted App needs more: [Deploy accounts](deploy-accounts.md#the-github-app).

## Versions

fact has one semver version, in the root `pyproject.toml`. Every workspace package takes it, and the code reads it as `fact.core.version.VERSION`. There are no git tags.

Before 1.0 a breaking change moves the minor and a compatible one moves the patch.

The version does not decide what is deployed: every hour the newest green commit of `main` reaches production, and a version bump does as soon as its CI is green ([Deploys](deploy-railway.md#deploys)). Never bump it to get a commit out sooner: run `Deploy` by hand.

Move the version with any change that affects projects. `sdk/api-snapshot.json` holds the public `fact.sdk` names and signatures and the JSON schemas of `.fact/project.yaml` and `.fact/schedules/<name>.yaml`, the step and harness protocols, and the sandbox contract (`fact.core.sandbox_contract`: the build arguments a project's Dockerfile gets, such as `FACT_STOCK_IMAGE`, and each requirement of a project's image). `sdk/tests/test_api_snapshot.py` fails when it changes and the version does not.

A removed, changed or newly required name is breaking, and the test fails when only the patch moved. A keyword-only parameter with a default added to a function or class member is compatible, and so is one more type taken by a parameter or by a class attribute a workflow sets (`fact.sdk.api_signatures`). The image's requirements go the other way: one added is breaking, one dropped compatible; a build argument added is compatible, one removed or renamed breaking.

The schemas of the files a project writes (`project.yaml`, a schedule) are judged by what still loads: a numeric bound relaxed is compatible; a bound made tighter, or a validation keyword added to a property that was already there (`minimum`, `maximum`, `multipleOf`, a length or count limit, `pattern`, `format`, `enum`, `const`, `uniqueItems`, `additionalProperties: false`), is breaking. A new property brings its own constraints and stays compatible (`fact.sdk.schema_bounds`).

A change no test catches moves the version too: a behaviour changed behind the same signature. A `.fact/` change that needs something new in fact raises the minimum of the `fact` range in `.fact/project.yaml` to that version in the same PR (`>=0.27.1`).

The test also compares with the snapshot on `origin/main` (skipped without it), so a hand-edited snapshot does not pass.

Each `.fact/project.yaml` declares the range of fact it works with (`fact: ">=0.29"`, npm syntax, required). Before 1.0 write a minimum alone, never `~` or an upper bound, so a new minor asks nothing of it. A project whose range excludes this version is refused, and the others go on: see [Workflow versions](../as-built/workflow-versions.md).

## Repository layout

Each Python package has its code in `src/fact/<name>/` and its tests in `tests/`.

| Path | What |
| --- | --- |
| `AGENTS.md`, `CLAUDE.md` | Instructions for agents; `CLAUDE.md` only imports `AGENTS.md` |
| `fact.yaml` | The factory settings of `fact dev`. Its `projects` list is deprecated: imported once into the registry, in dev only |
| `fact.production.yaml` | The hosted factory's overlay (`FACT_ENV=production`) |
| `pyproject.toml` | The uv workspace, fact's version, and the ruff, ty, import-linter and pytest settings |
| `importlinter-cycles.toml` | The import-linter rule against import loops inside a package ([why its own file](../as-built/README.md#package-dependencies)) |
| `core/` | `fact.core`: settings, logging, database models, migrations, artifact store, shared types |
| `api/` | `fact.api`: the FastAPI app |
| `worker/` | `fact.worker`: the Temporal workers and activities |
| `sdk/` | `fact.sdk`: the step library and workflow base class project workflows import |
| `harness/` | `fact.harness`: the `fact-harness <name>` command run in the sandbox (`claude-code`, `codex`, `pi`) |
| `cli/` | `fact.cli`: the `fact` command |
| `web/` | The React UI; `web/design/` holds the design tokens, their rendered page and the master mockup |
| `site/` | The public website `sofact.dev` |
| `brand/pencil/` | Sources of the generated pencil images, in LFS and never shipped; `scripts/pencil_masks.py` makes the masks the UI and the site show |
| `scripts/` | Development, CI and deploy scripts, all Python, with their tests in `scripts/tests/` |
| `testing/` | Test helpers every package's tests import by name: the one way to start a Temporal environment, the pinned Temporal CLI and time-skipping test server, CI's test shards and their durations, the report of a stuck test |
| `docker/` | The images: `api`, `temporal`, `temporal-ui`, `cloudflared` and `demo` |
| `deploy/temporal/` | The `temporal` image's config, entrypoint and server with fact's authorizer |
| `deploy/supabase/emails/` | Supabase Auth's six sign-in emails, in the layout of fact's emails, with their subjects in `subjects.json`: every deploy sets them on Supabase (`scripts/supabase_deploy.py`) |
| `.railway/railway.py` | The hosted factory as Infrastructure as Code |
| `.github/workflows/` | CI (which deploys version bumps), the `Deploy` workflow (every hour the newest green commit of `main`, or a commit by hand), the `Railway plan` workflow, and the daily tare dashboard |
| `.fact/` | fact's own project config, workflows, prompts, sandboxes and scheduled tasks |
| `builtin/.fact/` | fact's built-in workflows (AI edit, an experiment's or a comparison's analysis, a gate's chat, a chat on results) and their prompts, which each project's runner serves |
| `docs/` | The docs, indexed in [`docs/README.md`](../README.md) |
| `.claude/` | Claude Code's settings |

The tare dashboard is published on GitHub Pages through the composite action of [tare's own repository](https://github.com/Kahncode/tare); its data is on the orphan branch `tare-data`.

fact commits no skill of its own. Skills come from the `kahnclaude` plugin, enabled in `.claude/settings.json`: a copy in the repository drifts from the plugin's.

## Tech stack

| Part | Choice | Why |
| --- | --- | --- |
| Language | Python 3.15, uv workspace | One lockfile, namespace packages `fact.*` |
| Orchestration | Temporal | Durable workflows. Why: [Temporal as the engine](../adr/2026-11-24-temporal-as-the-engine.md) |
| API | FastAPI, Pydantic v2 | Plain routers, typed models |
| Database | SQLAlchemy 2 async ORM; SQLite locally, Postgres hosted | A plain ORM, no extra abstraction layers |
| CLI | Typer | The `fact` command |
| Settings | pydantic-settings and `fact.yaml` | Layered config, overridden by `FACT_*` variables |
| Web UI | Vite, React, TypeScript, TanStack Router and Query, Tailwind CSS, pnpm | A typed client generated from the API's OpenAPI snapshot |
| Site | Astro (static), Tailwind CSS, pnpm | |
| Lint and format | ruff check (`select = ALL`), ruff format (120 columns) | Enforced by pre-commit |
| Types | ty, on each package's `src/` (`[tool.ty]`) | Fast enough to run on the whole code at every check (about a third of pyright's time), and from the makers of uv and ruff. [Type checking](#type-checking) |
| Package boundaries, no import loops | import-linter | Checked by pre-commit and CI |
| Tests | pytest with pytest-asyncio (auto mode), pytest-timeout (60 s), pytest-randomly and pytest-xdist | A deadlocked test fails with its stack; the order is shuffled on each run |

The API started from [Kahncode/py-fastapi-template](https://github.com/Kahncode/py-fastapi-template).

### Type checking

`uv run ty check` runs in `scripts/check.py lint` and CI's `lint` job, not in pre-commit. Its version is `fact-sdk`'s dependency, since `fact-check` runs the same ty on a project's `.fact/` with rules of its own ([workflows](../as-built/workflows.md#types)). Its settings are `[tool.ty]` in the root `pyproject.toml`:

- It checks the `src/` of the six packages, not their tests nor `scripts/`. A warning fails it like an error.
- Make a type precise before anything else: a narrower type, or a check for `None` that fails clearly, not a cast or a wrapper added only for ty when a better type would do.
- A line ty is wrong about takes `# ty: ignore[<rule>] - <reason>`. An ignore without its rule, or no longer needed, fails the check; `# type: ignore` has no effect.
- It checks as on Linux whatever the machine, so the answer is the same everywhere: a call only Windows has takes an ignore where ty reports it (it skips code behind a `sys.platform` check).
