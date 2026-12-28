# Commands

Every command of fact's repository, by what you are doing. Run Python commands from the repository root with `uv run`, and `pnpm` commands in `web/` or `site/`. Set up first: [Development](development.md#set-up).

**The CLI operates the factory's machine, nothing more.** Everything fact does (tasks, runs, gates, instructions, projects) happens in the UI over the API, so never add a command for it. An agent that needs it calls the running API (`settings.api_url`, such as `POST /api/v1/runs`).

## Install

| Do | Command |
| --- | --- |
| All of the below | `uv run python scripts/setup.py` |
| Python packages | `uv sync` |
| The git hook, whose checks run the Python packages and pinned tools of this table | `uv run python scripts/git_hook.py` |
| The web UI's dependencies | `pnpm install --frozen-lockfile` in `web/` |
| The pinned tools the tests and the git hook use (betterleaks, the Temporal CLI, the time-skipping test server), once | `uv run --no-project python -I scripts/install_tools.py` (name tools after it for only those) |

Never run `pre-commit install`. Every worktree of a clone shares one hook, and that command ties it to the checkout it ran in: once that checkout is deleted, no commit works. `scripts/git_hook.py` writes a hook that runs `uv run pre-commit` in the checkout being committed in.

Every hook of `.pre-commit-config.yaml` is a `local` one running a tool that is already installed. Why: pre-commit builds each remote repository an environment of its own, and betterleaks' downloaded a Go toolchain and compiled it, 1 to 2.5 minutes of every run's setup, with the same binary already in the sandbox image.

fact's sandbox image already has the last three. A test never downloads them: without betterleaks a scan fails saying so, without the pinned Temporal CLI the tests use the `temporal` on PATH, else fail saying so, and without the pinned test server a time-skipping test fails saying so.

## Check a change

| Do | Command |
| --- | --- |
| Run the checks the change needs | `uv run python scripts/check.py` (`lint` or `test` alone; `--paths <path> ...`) |
| Lint Python, fixing what it can | `uv run ruff check . --fix` |
| Format Python | `uv run ruff format .` |
| Check types (each package's `src/`) | `uv run ty check` |
| Check package boundaries and import loops | `uv run lint-imports --no-cache pyproject.toml importlinter-cycles.toml` |
| Check the 300-line limit | `uv run python scripts/file_lengths.py` |
| Check the size of `AGENTS.md` (32 KiB) | `uv run python scripts/agents_size.py` |
| Check that nothing reads `docs/` | `uv run python scripts/docs_inert.py` |
| Check that liveness is only `process_alive` | `uv run python scripts/process_liveness.py` |

`scripts/check.py` is what a run's `Checks` step runs (`.fact/repo.yaml`). It reads the diff of `origin/<default branch>...HEAD` plus uncommitted and untracked files. Lint follows the paths as CI's `paths` job does; the tests are a short list, and CI alone runs the full suite:

- A change of only docs runs nothing, but `agents_size.py` for a changed `AGENTS.md`.
- Python paths run ruff, the formatter, `ty check`, `lint-imports` (package boundaries and import loops), `docs_inert.py` and `process_liveness.py`; `.fact/`, `builtin/.fact/` and `sdk/` also run `fact.sdk.check`; what the docs for agents are written from (`core/`, `api/`, `sdk/`, the authoring rules, their sources) also runs `agent_docs.py --check`.
- Any path outside docs, `web/` and `site/` runs the test files the change adds or edits, and the few that check the whole codebase (`WHOLE_CODEBASE_TESTS` in the script: the routes, the models, the migrations, the SDK, the demo). It does not guess which other tests the change could break: whoever wrote it runs those, by file name, and CI the rest.
- `web/`, `api/openapi.json` and `core/src/fact/core/rootless_docker/` (the setup steps the UI shows) run in `web/` ESLint and Prettier on the changed files (on all of them when their config, `package.json`, the lockfile, a `tsconfig` or `src/styles/index.css` changed), `pnpm typecheck`, and the tests: those that import a changed file (`vitest related`) when only `web/src/` changed, else all of them. An ESLint error the change causes in a file it left alone shows in CI, which lints all of `web/`. Why: ESLint's typed rules over the whole UI made this step take about 4 minutes, however small the change.
- A committed pencil mask (`web/public/brand/pencil/`, `site/src/assets/pencil/`) runs `pencil_masks.py --check`.
- Any change but docs runs `file_lengths.py`, last.

It prints each command as `$ ...`, and a failure does not stop the others. Its `lint` fixes what it can; CI's never fixes. Put the mode before `--paths`, which takes every argument after it.

## Tests

Read the [testing rules](testing.md) first. An agent session runs the tests of its own change, never the whole suite: that is CI's.

| Do | Command |
| --- | --- |
| One package | `uv run pytest core/tests` |
| One file or one test | `uv run pytest path/to/test_file.py::test_name` |
| In-process, for a debugger or `-s` | add `-n0` |
| The database tests on Postgres | `FACT_TEST_DATABASE_URL=postgresql://<server>/postgres uv run pytest core/tests api/tests` |
| The web UI's unit and component tests | `pnpm test` (`pnpm test:watch`) in `web/` |
| The web UI's Playwright scenarios | `pnpm e2e` (`--workers`, `--repeat-each`) in `web/` |
| A screenshot of every page, in both themes, at desktop and phone width | `pnpm e2e:screens` in `web/` |

Tests run in parallel by default: `-n auto`, at most 4 workers.

On Postgres each test gets a fresh database, so the server's user must be able to create databases.

Playwright needs its browser once: `pnpm exec playwright install --only-shell chromium`. fact's sandbox has it.

`pnpm e2e:screens` clears `web/e2e/.screens/` and writes `<page>-<theme>.png` there (git-ignored), and `<page>-390-<theme>.png` at a phone's 390 px, to compare before and after a UI change. A page still showing a `Loading the …` state after the timeout fails instead of being taken.

## The web UI and the site

| Do | Command |
| --- | --- |
| Dev server | `pnpm dev` |
| The web UI's dev server on `app.sofact.dev`'s data, at `http://127.0.0.1:5176` | `pnpm dev:hosted` in `web/` ([how](../../web/README.md#on-the-hosted-factorys-data)) |
| Lint (ESLint and Prettier) | `pnpm lint` (`pnpm format` fixes the formatting) |
| Type-check | `pnpm typecheck` |
| Build | `pnpm build` (`SITE_ENV=production` for the site's live build) |
| The built site with its signup routes | `pnpm preview:functions` in `site/` |

All but the last exist in both `web/` and `site/`; the site's `pnpm test` covers its signup. More in [`site/README.md`](../../site/README.md).

`pnpm preview:functions` needs no account: without `RESEND_API_KEY` in `site/.dev.vars` the confirmation link prints, and a confirmed address goes to `site/.dev-contacts.json`.

## Regenerate generated files

CI fails on a stale generated file, the site's figures aside. Never edit one by hand.

| File | After | Command |
| --- | --- | --- |
| `api/openapi.json` | An intended API change | `uv run python scripts/openapi_snapshot.py`, then `pnpm gen:api` in `web/` |
| `web/src/api/schema.ts`, `web/src/api/limits.ts` | `api/openapi.json` changed | `pnpm gen:api` in `web/` (`pnpm gen:api:check`) |
| `api/route-policies.json` | A new route, or a changed class or policy | `uv run python scripts/route_policies_snapshot.py` |
| `sdk/api-snapshot.json` | An intended change to `fact.sdk`, the project or schedule schema, the step or harness protocol, or the sandbox contract | `uv run python scripts/sdk_snapshot.py` |
| `web/design/css/tokens.css` and the token block of `web/src/styles/index.css` | `web/design/tokens.json` changed | `uv run python scripts/design_system.py` (`--check`) |
| `deploy/supabase/emails/` | The layout of fact's emails (`fact.api.invitations.emails`) changed | `uv run python scripts/supabase_emails.py`, then commit them: the next deploy sets them on Supabase ([Supabase's sign-in emails](deploy-accounts.md#supabases-sign-in-emails)) |
| `site/src/styles/tokens.css` | The same | `uv run python scripts/site_tokens.py` (`--check`) |
| `site/src/data/facts.json`, the site's figures | When they are refreshed | `uv run python scripts/site_facts.py` |
| `core/src/fact/core/agent_docs_pages/`, the docs for agents | A change to `fact.sdk` (a docstring too), a schema or protocol in the SDK snapshot, `api/openapi.json` or `api/route-policies.json`, the authoring rules (`builtin/.fact/prompts/shared/authoring_*.md`), `scripts/agent_docs_sources/`, or fact's version | `uv run python scripts/agent_docs.py` (`--check`) |
| The pencil images' masks in `web/` and `site/` | A source in `brand/pencil/` changed | `uv run scripts/pencil_masks.py` (`--check`) |

Move fact's [version](development.md#versions) before `sdk_snapshot.py`: it refuses while the version has not moved far enough. Run `agent_docs.py` last, after the other snapshots, which it reads.

The pre-commit hook runs `pencil_masks.py` when a source or the script changes, and fails when a mask changed: commit again with the masks. It does not run when only a mask changes: `scripts/check.py lint` and CI's `lint` job check that each mask matches its source.

## Run the factory

Never start, stop or re-pin the running factory while developing, unless the person asks. How to run fact on its own tasks is in [Dogfooding](dogfooding.md); how each command works is in [The fact command](../as-built/factory-cli.md).

| Do | Command |
| --- | --- |
| Run Temporal, the API, the runner and the UI from the source tree | `uv run fact dev` |
| Change what `fact dev` asked at its first start, the GitHub App | `uv run fact dev --configure` (also with `--pinned`, `--follow`) |
| Pin a version | `uv run fact use <ref>` |
| Run the pinned version | `uv run fact dev --pinned` |
| Run pinned, and upgrade each time `main` moves | `uv run fact dev --follow main` |
| The same, only when fact's version changes | `uv run fact dev --follow main --on version` |
| See the versions, their workers and open runs, and whether an upgrade is due | `uv run fact versions` (`--ref`) |
| Stop the processes; open runs carry on at the next `fact dev` | `uv run fact shutdown` |
| Remove what drained versions and ended runs left | `uv run fact cleanup` (`--dry-run`, `--older-than 30d`) |
| Wipe the factory's data and sandboxes | `uv run fact reset` (`--dry-run`, `--yes`) |
| Switch the scheduler, or see what it would start | `uv run fact scheduler on\|off\|status` |
| Start the next ready task of each project, even while it is off | `uv run fact scheduler run-next` |

`fact dev` prints the UI's URL (`http://localhost:5173`). A second `fact dev` on the same data folder is refused.

The scheduler is on unless `fact scheduler off` turned it off; an API restart keeps the choice. The switch exists in dev only.

`fact cleanup` is safe at any time, with the factory running or stopped, and never touches an open run. It deletes the artifacts, step logs and workspaces of every ended run and keeps their database rows, so costs stay. `--older-than` only keeps what more recent runs left.

`fact reset` refuses while `fact dev` runs. `.env`, `fact.local.yaml`, the source tree and GitHub's labels stay, so a `fact:needs-human` issue stays held.

## Runners

Joining a machine to a pool is in [Connect a runner](connect-a-runner.md).

| Do | Command |
| --- | --- |
| Join a pool from this machine | `fact runner join --api <url> --pool <project>/<pool> --token <token>` (`--type docker\|local`, `--slots <n>`, `--env-file <path>`, `--no-service`, `--yes` to ask nothing) |
| Change what all pools share (slots, harnesses, sign-ins, usage reserves), or how this machine runs one pool and its own sign-ins | `fact runner configure [<project>/<pool>]` (`--slots <n>` for the machine; `--type docker\|local`, `--env-file <path>` for a pool) |
| Connect a project of the local factory, run in its checkout while `fact dev` runs | `uv run fact runner join --dev --pool <project>/<pool> --token <token>` (`--type`, `--slots`, `--yes`) |
| Change what the local factory's runner was told | `uv run fact runner configure --dev [<project>/<pool>]` (`--slots`, `--type`) |
| Leave a pool, revoking its token | `fact runner leave <project>/<pool>` (`--force`) |
| See the service and each pool | `fact runner status` |
| Start or stop the service | `fact runner start`, `fact runner stop` |
| Install or remove the service | `fact runner service install`, `fact runner service uninstall` |
| Update the installed `fact` command to the factory's version, runs going on | `fact runner update` |
| Remove the runner, its tokens and its home | `fact runner uninstall` (`--yes`, `--force`) |
| Run a runner in the foreground | `uv run fact runner` (`--pool` and `--token` in pairs, `--api`, `--slots`, `--machine-id`, `--no-follow`) |

`leave` and `uninstall` refuse while a pool has runs going on; `--force` goes ahead, and those runs fail.

`--no-follow` runs this checkout's runner alone, instead of following the API's version.

## Single processes and images

| Do | Command |
| --- | --- |
| Run the API | `uv run python -m fact.api` |
| Run one foreman's pass over each project, then exit | `uv run python -m fact.api.foreman --once --max-seconds 60` |
| Run the foreman, the always-on service | `uv run python -m fact.api.foreman` |
| Migrate the factory database to head and exit | `uv run python -m fact.core.migrate` |
| Build the API image | `docker build -f docker/api.Dockerfile -t fact-api .` |
| Check the built API image | `uv run --no-project python scripts/image_smoke.py fact-api` |
| Build the demo image | `docker build -f docker/demo.Dockerfile -t fact-demo .` |
| Check the built demo image, on a tiny bundle the check writes | `uv run --no-project python scripts/image_smoke.py --demo fact-demo` |

An API migrates its database when it starts, so never point one at the running factory's data folder. To try a change on real data, copy the database into a folder of its own and set `FACT_DATA_DIR` to it.

`--once` gives every project that is not quiet one pass, due or not, each with its own time limit. It exits 1 when another process was passing over one of them, which it leaves alone.

`fact dev` runs the foreman with a pass over each project every 10 minutes and a 60 s limit.

## Seeded data and the demo

What the seeded API holds is in [Demo and seeded data](../as-built/demo-and-seeded-data.md).

| Do | Command |
| --- | --- |
| Open a seeded factory in the browser, to review the UI | `uv run python scripts/seeded_factory.py` (`--bare`, `--no-browser`) |
| Run the seeded API alone | `uv run python scripts/seeded_api.py --port 8765` (`--bare`, `--template <dir>`, `--write-template <dir>`) |
| Make a demo bundle | `uv run python scripts/demo_snapshot.py ...` ([Deploy the demo](deploy-demo.md)) |
| Preview a demo bundle | `uv run python -m fact.api.demo --bundle <bundle>` (`--port`) |

`seeded_factory.py` serves the API on 8766 and its own Vite on `http://127.0.0.1:5175`, beside a running `fact dev`. It opens the admin's one-time sign-in link; a private window shows `demo`'s public view. It never touches the running factory's data, and Ctrl-C removes its own.

`--bare` seeds no project.

## Housekeeping

| Do | Command |
| --- | --- |
| Remove done worktrees and local branches | `uv run python scripts/worktree_cleanup.py` (`--dry-run`) |
| Plan or apply the hosted project's configuration | `uv run --group deploy python scripts/railway_config.py plan` ([Deploy on Railway](deploy-railway.md)) |

`worktree_cleanup.py` removes clean worktrees and branches whose PR is merged or closed, whose upstream is gone or that hold nothing `origin/main` lacks, and leftover folders in `.claude/worktrees/`. It never removes the factory's pins.

VS Code has launch configurations for `fact dev`, the cloud runner, the seeded factory and the site, and tasks to pin `main` and to clean up worktrees.

## In the UI, not the CLI

| Do | Where |
| --- | --- |
| Start a task, or mark it ready | **Run now** or **Mark ready** on its page in the project's Tasks tab |
| Follow a run, stop it, add an instruction | Its page |
| Answer what waits on you | The Inbox |
| Pause a project's new runs | **Pause project** in its Settings tab |
| Check a repository's setup, create fact's labels | **Repository setup** in the project's Settings tab |

**Run now** is on when a task is ready, not held and its dependencies are done; it takes optional instructions for the run. When it is off, it says why ([the rule](../as-built/task-holds.md#run-now)). Through the API, a factory admin's `override_deps` on `POST /api/v1/runs` ignores a parent not ready and unfinished dependencies, never a hold.
