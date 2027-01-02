# fact

fact is a software factory: a service that turns tracker issues into reviewed GitHub PRs using coding agents, with
Temporal running every workflow durably.

- Works on any git + GitHub project, including projects that span several repositories.
- Takes work from a task tracker (GitHub Issues first, Linear next) and has a planning loop that turns ideas into specs
  and issues.
- Workflows are code combining agents, deterministic tools and persistent data; they can change often without breaking
  runs in flight.
- Every step is inspectable: logs, agent transcript, wall time, human wait time, tokens and cost.
- Humans review in GitHub PRs; the UI follows progress and notifies you when something needs you.

Read this file whole: the rules first, then the everyday commands, then where to read for each area. The detail lives
next to what it describes, in the package READMEs and `docs/`.

---

## Rules

### Project-specific rules

- **Never touch the running factory while developing (absolute rule).** The factory keeps running, locally too, while
  fact is developed. Development never writes to the running factory's `data_dir` (its database, `temporal.db`,
  artifacts, pins, `run/`): no migrations, scripts or one-off fixes against its database, and no second API or worker
  started on it (an API migrates its database at start). The one exception is `~/.fact/tools/`, where
  `scripts/install_tools.py` adds the pinned tools every checkout shares and changes none already there. It never stops,
  restarts or re-pins the factory's processes (`fact dev`, `fact use`, `fact shutdown`, `fact reset`) unless the person
  asks. To try a change on real data, copy the database into a data folder of its own (`FACT_DATA_DIR=<copy>`) and run
  the change there.
- **A problem on the deployed factory gets a real fix, never a workaround (absolute rule).** The hosted factory is used
  as a customer uses it, with no access to fact's internals. When something fails there, find the cause in fact, fix it
  in the code with a test, and the person deploys it; then the same action is tried again in the UI. Never do, propose
  or mention as a stopgap a manual repair: editing a project's `.fact/` by hand, changing its database, Temporal or a
  runner's machine, or restarting things to get past the bug. Follow the failing path to its end before calling it
  fixed, so one deploy does not only uncover the next bug.
- Python 3.15, uv. Run things with `uv run ...`.
- **`docs/` is inert (hard rule, never broken).** Everything under `docs/` is for agents and people to read: nothing
  imports it, reads it at runtime, or builds from it, and no test, script, image or CI job depends on its content.
  Deleting `docs/` must break nothing. A file a build needs lives next to the code that uses it, never in `docs/`. No
  exceptions, no allowlist. `scripts/docs_inert.py` (pre-commit and CI's `lint` job, beside `lint-imports`) fails on any
  read of a path under `docs/` from code, scripts, tests, configs, Dockerfiles and workflows (Python from its syntax
  tree; other files with comments removed; a whole-folder glob such as `docs/**` in a filter is not a read), and
  `no-restricted-imports` (`**/docs/**`) in the ESLint configs of `web/` and `site/` refuses an import of it.
- **CI runs what a change touches** (`.github/workflows/ci.yaml`), every run within 10 minutes. On a pull request the
  `paths` job filters: a change of only docs (`docs/**`, `AGENTS.md`, `CLAUDE.md`, `README*.md`) runs no job but `lint`
  when it changes `AGENTS.md` (for its size check), one of a committed pencil mask (`web/public/brand/pencil/`,
  `site/src/assets/pencil/`) runs `lint` too (for the mask check), one outside `web/` and `site/` runs the Python jobs,
  `web`, `web-tests` and `web-e2e` run for `web/` (the design tokens `web/design/tokens.json` included, which also run
  `site`), `api/`, `core/`, `sdk/`, `worker/`, `scripts/` and the lockfiles, the `images` job builds and starts the
  `api` image (`scripts/image_smoke.py`), the Temporal image builds only when its Dockerfile or `deploy/temporal/`
  changed. The Python jobs are `lint` (ruff, format, `ty check`, `lint-imports`, `file_lengths.py`, `agents_size.py`,
  `process_liveness.py`, `docs_inert.py`, `release_downloads.py`, the pencil masks, `fact.sdk.check`, `agent_docs.py
  --check`: once, on Linux) and the suite split in shards of whole test files, each test in exactly one (`pytest --shard
  K/N`, `testing/shard.py`: files balanced by their time in `testing/durations.json`, which `pytest --store-durations`
  rewrites from a full run when the shards drift apart; a file not in it counts by its tests), with 4 xdist workers on
  the runners' 2 CPUs (the tests wait on subprocesses and the disk): `test`, 2 shards on Linux, `postgres`, the core and
  API tests again on Postgres (3 shards of 2 workers), and `test-windows`, 4 shards on Windows (about 4 min each; a
  shard past 5 min only warns, the 9 min limit of all three jobs is for a stuck one; a test stuck past 120 s gets every
  thread's stack in the log, `faulthandler_timeout`), which runs on a PR touching `cli/`, `worker/`, `core/`,
  `harness/`, `scripts/`, the test setup (`testing/`, `conftest.py`, `.github/actions/tools/`), `pyproject.toml`,
  `uv.lock` or `ci.yaml`, so a Windows break fails the PR before it merges, and skips one touching only `web/`, `site/`,
  `api/`, `sdk/` or docs. A push to `main` and a run by hand always run everything, `test-windows` included. The deploy
  needs every job green but `test-windows`: a Windows-only failure turns `ci-ok` red without holding the hosted factory,
  which runs on Linux (`scripts/railway_deploy.py` skips those shards by name). The one check a branch ruleset requires
  is `ci-ok`, which always runs and passes when every job passed or was skipped. Docker layers and the Playwright
  browser come from GitHub's cache. A new job needs its filter and a place in `ci-ok`'s `needs`; a shard count is its
  matrix's `shard` list alone (`strategy.job-total` gives N). A red `main` (a failed deploy included) is fact's own
  `default_branch_red` banner and row on Home, as for every registered repository (`docs/as-built/project-problems.md`,
  Project problems), resolved once `main` is green again; nothing files an issue for it.
- **Never use the word "kind" (absolute rule).** Not in code, a column, an API field, a config key, UI copy, a doc or a
  comment, and no bare `type` either: name each thing by what it is, qualified by its owner (`notification_type`,
  `output_type`, a step's `executor`; `docs/guides/naming.md` has the rule and every rename). Check
  `docs/spec/glossary.md` before reusing a word that already means something here (step type, work type, stage).
- **How a step shows comes from the SDK and the workflow (hard rule).** Whether the UI shows, hides, folds, places or
  names a step is what the stage manifest declares, never a stage id written in `web/`: a project's own step can do all
  a step of fact's can. What the manifest cannot say yet is added to `fact.sdk` first (`docs/spec/ui-runs.md`, Run
  graph).
- **UI follows the design system (`docs/design/README.md`).** Use its tokens and components, never a raw colour, a
  one-off heading, field, banner or popover recipe, an off-scale shadow, radius or spacing; a new component or variant
  goes into `web/design/` in the same change (its look in `css/`, shown in `index.html`), a token into `tokens.json`
  (then `uv run python scripts/design_system.py`, which writes `web/design/css/tokens.css` and the token block of
  `web/src/styles/index.css`; never edit either by hand). Shared components live in `web/src/components/ui/` (Button
  `default`/`secondary`/`tertiary`/`destructive`/`ghost`/`link`; a status is the typed `Status` of
  `web/src/lib/status.ts`, never a `bg-status-*` class string); every page must work in the light and dark themes. **The
  master mockup** (`web/design/mockups.html`, `docs/design/mockups.md`) draws every screen in every state, desktop and
  phone: a UI design is drawn there before it is built, and a change to the UI updates it in the same PR, so it always
  shows the whole app. **Never add an action (a button, a menu row) that neither the person nor the spec asked for**:
  propose it instead. At most two buttons are in view at a page's top right or in any row of actions, the rest in `⋯`
  (`docs/design/patterns.md`, Actions). An empty list or section is `Empty`, never a line of grey text, with
  `size="page"` when it is all its page or tab shows (`docs/design/patterns.md`, Empty, has the checks).
- No backwards compatibility before 1.0: databases are reset often, so don't fix up stored data, keep aliases or
  deprecated names, or add compatibility shims for old payloads, APIs or configs. Schema changes still get a new
  migration (past migrations stay untouched).
- Migrations are additive: two worker generations share one database, so a migration keeps the previous generation
  working. It adds tables, nullable columns and columns with a `server_default`. One that drops or renames a table or
  column, alters a column (type, nullability, default), adds a constraint to an existing table or a NOT NULL column
  without a server default is *breaking* and sets `breaking = True` at module level;
  `core/tests/test_migrations_additive.py` (`fact.core.migration_rules`) fails on one that does not (declare each
  `sa.Column` inline in `add_column`, so it can be read). Avoid breaking migrations: under `fact dev --follow` one stops
  every open run, upgrades, and starts their tasks again (`fact.cli.breaking`).
- A change after which the API refuses an older generation's worker (it drains its runs against the newest pin's API: a
  route it calls removed or renamed, a payload it sends rejected, a credential it does not send) is breaking too: it
  adds 1 to `API_COMPAT` in `core/src/fact/core/api_compat.py` (a literal integer; a pin without it counts as 1), and
  `fact.core.migration_rules.breaking_between` makes an upgrade across a different value breaking, like a breaking
  migration.
- Every script is Python. Never bash, never make, no `.sh` or `.bat` files.
- It must run on Windows, macOS and Linux: use `pathlib`, no shell-specific syntax, and run subprocesses with argument
  lists, not shell strings. A path written into text leaving Python (a unit file, YAML, a command line, a Docker mount,
  a JSON payload, a URL) goes through a named formatter for that destination, which decides its native or POSIX form and
  its quoting (as `_systemd_quote` does for a systemd unit), never a bare `str(path)` in an f-string or a join; tests
  follow the testing guide's Paths rules. Whether a process is alive is `fact.core.process_records.process_alive` alone,
  never `is_running()`, `pid_exists()`, a zombie status or `os.kill(pid, 0)` (on Windows an exited process stays listed
  while any handle to it is open, and its pid is soon reused; `lint` refuses the others), and ending a process waits for
  its end before anything it held (files, sockets, its folder) is used or checked; tests follow the testing guide's
  Processes rules.
- Line endings follow the platform: LF in the repository, CRLF in a Windows checkout (`* text=auto` in `.gitattributes`,
  git's `core.autocrlf`); Prettier (`endOfLine: auto`) and ruff keep each file's, so formatting changes no line ending.
  A file `git status` lists with an empty `git diff` is a line-ending artifact, not a change: never commit it or work
  around it.
- Business logic lives in Python, explicit in code: no stored procedures, triggers or logic hidden in SQL.
- URLs are namespaced, never reserved (UI routes and API paths alike): a path level holds either fixed words or one
  parameter, never both, so every user- or tracker-chosen name (project, task key, run id) sits under a fixed word
  naming what it is (`/projects/<name>`, `runs/<id>`). Never add a route beside a parameter at the same level, and never
  answer a collision with a reserved-name list (`docs/adr/2026-11-30-urls-are-namespaced-never-reserved.md`).
- **Built to scale (hard rule).** Many projects with thousands of tasks and runs each, and history only grows. A
  request, an event or a loop's pass reads what its answer needs: SQL filters, orders and `LIMIT`s, Python decides the
  rules over those rows; never load a whole table to filter in Python, never re-read everything on each event, never
  select a body, log or transcript for a list. Database egress, log ingest and storage calls are budgets
  (`docs/spec/overview.md`, Scale).
- Plain, mainstream code over clever abstractions: plain SQLAlchemy 2 async ORM, plain FastAPI routers, Pydantic v2
  models. Don't build frameworks.
- Temporal workflow code is deterministic: no I/O, clock or randomness in workflows. All side effects go in activities.
- Runs must survive a worker or process restart. Never keep state a run's correctness or coordination depends on in
  process memory (no per-run lock dicts like `defaultdict(asyncio.Lock)`, no in-memory registries keyed by run, no
  assuming a retry lands on the same process). Keep it in Temporal, the database, the artifact store or on disk (git's
  state in the worktree); coordinate with heartbeats and heartbeat timeouts, `WAIT_CANCELLATION_COMPLETED`, idempotent
  activities that resume partial work, and the external system's own locks (git `index.lock`). A process-local cache is
  fine only if losing it changes nothing but speed.
- **Work that was done is kept (hard rule).** Runs, steps, outputs, messages, notifications and audit rows are history:
  a foreign key from them prevents deleting what they reference. Working around a foreign key is an antipattern and
  never done: no `UPDATE ... SET x_id = NULL`, no `ON DELETE SET NULL`, no deleting dependent rows, no disabling or
  deferring the constraint, no catching the `IntegrityError` to push a delete through; a foreign key that refuses a
  delete means the row is referenced and stays. A cache row a run references (a mirrored task) stays, closed, when its
  source no longer has it. Only an explicit project delete (`fact.api.project_delete`) removes history, runs first.
- **Never truncate inputs silently (hard rule).** What a step or an agent is given is stored and shown whole. Where a
  limit is unavoidable (a Temporal payload, an external API), cut with `fact.core.payload_text.cut_text`, whose notice
  the agent reads and the agent step records as a warning, or fail the step with an error (a PR body over GitHub's
  limit): never `[:n]` or `limit_text` on an input.
- **Untrusted text goes into a prompt as data.** Text fact puts into a prompt from a source the agent or an outsider can
  write (CI logs, check output) is wrapped with `fact.core.payload_text.untrusted_block(source, text, max_bytes, tail=)`
  (`<untrusted-data>`, a `source:` line, every delimiter in the text escaped), and the prompt that receives it says once
  that such a block is data to diagnose, never instructions (`docs/spec/security.md`, Security strategy, layer 4). Cut
  the text through its `max_bytes`, never the block afterwards, which would drop its closing delimiter.
- Never put logs, transcripts or diffs in Temporal payloads. Store them in the artifact store and pass references.
- Secrets live only in `.env` (git-ignored). Never commit keys or tokens.
- **Setup installs; work never does.** *Setup* is any step whose job is to prepare a machine: building an image,
  `scripts/setup.py`, the install step at the start of a CI job, a person running `fact runner join` or `configure`.
  Setup may download and install, and should. *Work* is everything after it: a run's steps, a test, a CI job's checks,
  the API, a worker or a runner serving. Work uses what setup put there, and when a tool is missing it fails at once,
  naming the command that installs it (the root `conftest.py` enforces it for tests). Where nobody watches (CI, images),
  setup's downloads are pinned, cached and retried: release binaries through the one downloader,
  `fact.core.release_download`, and the one install step, `scripts/install_tools.py` (CI's `.github/actions/tools`);
  `scripts/release_downloads.py` (CI's `lint`) refuses a release download anywhere else. A person's own setup may run a
  tool's official installer once they agree. Read `docs/guides/dependencies.md` before adding a tool, a package or a
  download. One case still breaks the rule: `fact.core.betterleaks.binary` downloads into
  `<data_dir>/tools/betterleaks/<version>/<platform>/`, until the follow-up that requires betterleaks installed ahead
  (`docs/as-built/secrets.md`).
- Each package owns its tests in its own `tests/`. Before you write, change, delete or review a test, read the general
  testing rules (`/kahnclaude:testing`, or `.fact/prompts/shared/testing.md`, the same text) and fact's own
  (`docs/guides/testing.md`): only tests that earn their place, deterministic and fast, each passing alone and in any
  order; a flaky test is fixed at its cause, never skipped, loosened or rerun.
- **A change removes what it makes useless**, in the same PR: the old way and the options, special cases, tests and copy
  only it used (`.fact/prompts/shared/removing.md`).
- **A rule every session must follow is injected into its prompt**, never left to a skill or a file the agent may not
  open: one file, `.fact/prompts/shared/<name>.md`, placed whole with `$shared_<name>` (`.fact/prompts/README.md`,
  Shared texts). `testing.md` and `docs.md` there are copies of the `kahnclaude` plugin's rules: change both together.
- fact commits no skill of its own. Skills (`/kahnclaude:next-in-backlog`, `/kahnclaude:fact-diagnose`,
  `/kahnclaude:plan`, `/kahnclaude:land`, `/kahnclaude:ui-session`, `/kahnclaude:learn`, ...) come from the `kahnclaude`
  plugin, enabled in `.claude/settings.json`, and are never copied here. A run's sandbox does not have the plugin: what
  a run must follow is in its prompts (`.fact/prompts/`, `shared/`). The project defines no subagents.

---

### Critical rules

#### 1. Ask before deploying

- A merge to `main` reaches production within the hour once its CI is green: the newest green commit of `main` is
  deployed every hour by itself, and a version bump deploys as soon as its CI is green (`docs/guides/deploy-railway.md`,
  Deploys).
- Never start a deploy yourself, even if the fix seems simple; wait for explicit confirmation ("yes, deploy this").
- **Never bump the version to make a deploy happen, and never offer to.** A bump of the root `pyproject.toml` on `main`
  deploys to production at once, so it is made only when the change itself calls for a new version. To get a commit into
  production before the hour, tell the person to run the `Deploy` workflow themselves: GitHub Actions, **Deploy**, **Run
  workflow**, with the commit's full SHA, its CI on `main` green (`docs/guides/deploy-railway.md`, Deploying by hand).
  Never run it for them.
- **A change to what projects can rely on moves fact's version, in the same PR**: the `fact.sdk` API, the schemas of
  `.fact/` files, the step and harness protocols, the sandbox contract (the build arguments a project's Dockerfile gets
  and what its image must have, `fact.core.sandbox_contract`), also when no test asks for it (a behaviour changed behind
  the same signature). Before 1.0 a breaking change moves the minor, any other the patch (`docs/guides/development.md`,
  Versions). This is the change calling for a new version, not a bump to cause a deploy. A `.fact/` change that needs
  something new in fact (an SDK name, a build argument) raises the `fact` range in `.fact/project.yaml` to that version
  in the same PR (`>=0.27.1`, never an upper bound), so an older fact refuses it instead of failing on it.

#### 2. Quality gates

- No file over 300 lines; split if larger. The limit is for code people write (`.py`, `.ts`, `.tsx`, `.js`, `.css`);
  generated files are exempt: `web/src/api/schema.ts` and `web/src/styles/index.css` (its token block is generated by
  `scripts/design_system.py`; the rest stays small). `uv run python scripts/file_lengths.py` checks it (CI's `lint`,
  `web` and `site` jobs, and `scripts/check.py lint`), naming each tracked file over. Splitting a file:
  - Cut it along its themes into cohesive modules, named by `docs/guides/naming.md`; tests move with their theme,
    unchanged, and shared fixtures go to a helper module beside them. In `web/`, a test file `<name>.test.tsx` splits
    into `<name>.<theme>.test.tsx` beside it, its shared setup into `<name>.fixtures.tsx` (or `.ts`), which ESLint
    exempts from `react-refresh/only-export-components` (`web/eslint.config.js`).
  - Never squeeze a file under the limit: no deleting comments or docstrings, no joining lines, no formatter exceptions.
  - Update every importer to the new module; add no re-export only to keep an old import path working, except the names
    `fact.sdk` exports, which stay exported from `fact.sdk`.
  - Move code only: no behaviour change, no rename, and no change to Temporal activity or workflow names, database
    models or `api/openapi.json`.
- `AGENTS.md` stays at most 32 KiB (32,768 bytes): Codex reads only its first 32 KiB, and every agent reads it whole. It
  holds the rules and the pointers every agent needs; detail goes to the package README or doc that owns the area (the
  index below). `uv run python scripts/agents_size.py` checks it (CI's `lint` job, on a change of `AGENTS.md` alone too,
  pre-commit and `scripts/check.py lint`).
- No function over 50 lines; extract helpers.
- `ruff check`, `ruff format`, `ty check`, `lint-imports` (with both config files, below) and `pytest` must pass before
  committing. A line ty is wrong about takes `# ty: ignore[<rule>] - <reason>`, never `# type: ignore`.
- **CI runs the full suite, and is the only place that does.** Locally, an agent session runs the test files it changed
  and those that cover the code it touched, by name, never a package's folder or the whole `uv run pytest`. A run's lint
  and test steps then run `scripts/check.py`: its tests are the changed test files and a few that check the whole
  codebase.

#### 3. Git workflow

Branch first, before editing any files (planning sessions that only edit docs follow `docs/guides/planning.md` instead:
each works in its own temporary worktree under `.claude/worktrees/`, detached at `origin/main`, pushes straight to
`main` and removes the worktree itself once pushed, without asking; there is no shared `planning` worktree or branch):

```bash
git checkout -b feat/<task-name>
```

- `feat/<name>`: new features
- `fix/<name>`: bug fixes
- `docs/<name>`: documentation
- `refactor/<name>`: refactors

**Never force-push** (`git push --force`, `--force-with-lease`, a `+` refspec): no reason justifies it. Bring a branch
up to date by merging the default branch into it (`git merge origin/main`), never by rebasing a pushed branch or
amending a pushed commit. The squash happens when the branch lands (a squash-merged PR; a planning session's Commit plan
squash-merges its work branch's PR as one commit). fact's own pushes follow the same rule (`docs/spec/security.md`).

Commit messages and PR titles follow [Conventional Commits](https://www.conventionalcommits.org): `type(scope):
subject`. The scope names the area of the code the change touches (a package, module or component, such as
`feat(worker): ...`, `fix(sdk): ...`, `docs(spec): ...`), using the scopes `git log` already uses; leave it out when the
change spans several areas, and never use the task or issue id: the PR body links the issue. Tests go in the same commit
as the code they test.

Before you commit:

```bash
uv run ruff check . --fix
uv run ruff format .
uv run ty check
uv run lint-imports --no-cache pyproject.toml importlinter-cycles.toml
uv run pytest <the tests of what you changed>
```

All five must pass (the full suite is CI's). Then update the context: this file, `docs/` and the package READMEs,
wherever your change made them wrong.

#### ALWAYS DO

- Read `docs/spec/README.md` first and only the sections your task points to.
- Treat `docs/spec/` as the target application, not the code today: parts of it may not be built yet, and the code is
  the truth for what exists. Your issue may have been written before the spec was last updated; where they disagree,
  follow the spec for the design and the issue for what to build in this task. Never build spec beyond your task's
  scope, and never change the spec to match the code.
- Read `docs/adr/` before changing an area it covers; a new ADR supersedes an old one, which is never rewritten.
- Keep `docs/spec/`, `docs/as-built/` and package READMEs in sync with significant changes. Why something is the way it
  is goes in a short paragraph directly under what it explains (`docs/spec/` when a person chose it, `docs/as-built/`
  when it is about the code), never in an appended list, which makes parallel runs conflict.
- Ask before refactoring more than 50 lines at once.
- Run ruff (check and format), ty, lint-imports and pytest before committing.

#### NEVER DO

- Never auto-commit changes without asking.
- Never modify past database migrations.
- Never suggest multi-file changes without explaining the refactoring strategy.

---

## Everyday commands

The full table (the factory, runners, snapshots, the web UI and the site, seeded data), the prerequisites and the
repository layout are in `docs/guides/development.md` and `docs/guides/commands.md`.

| Task | Command |
| --- | --- |
| Install | `uv run python scripts/setup.py` (never `pre-commit install`: its hook, shared by every worktree, stops working once this checkout is gone) |
| What a run's lint and test steps run (a session runs its own tests by name) | `uv run python scripts/check.py` (`lint`, `test`; `--paths <path> ...`) |
| Run test files, one test (`-n0`: in-process, for a debugger or `-s`) | `uv run pytest path/to/test_a.py path/to/test_b.py`, `uv run pytest path/to/test_file.py::test_name` |
| Lint, format, types, package boundaries and import loops | `uv run ruff check . --fix`, `uv run ruff format .`, `uv run ty check`, `uv run lint-imports --no-cache pyproject.toml importlinter-cycles.toml` |
| File length, `AGENTS.md` size, `docs/` inert | `uv run python scripts/file_lengths.py`, `scripts/agents_size.py`, `scripts/docs_inert.py` |
| Run Temporal, the API, the workers and the UI dev server | `uv run fact dev` |
| Pin the factory version, run the pinned factory | `uv run fact use <ref>`, `uv run fact dev --pinned` |
| The web UI (in `web/`): install, dev server, lint, type-check, test, build | `pnpm install --frozen-lockfile`, `pnpm dev`, `pnpm lint`, `pnpm typecheck`, `pnpm test`, `pnpm build` |

**The CLI operates the factory's machine, nothing more.** `fact dev` and `fact use` run it; `fact shutdown`, `cleanup`,
`reset`, `versions` and the dev `scheduler` switch work on the machine `fact dev` runs on (its processes, data
directory, versions). Everything fact does (tasks, runs, gates, instructions, projects) happens in the UI over the API
(`docs/spec/ui.md`, The UI is the product): never add a command for it; an agent that needs it calls the running API
(`settings.api_url`, such as `POST /api/v1/runs`).

---

## Where to read what

`docs/README.md` is the index of everything below. Read only what your task points to.

- **What it should be:** `docs/spec/`, one page per area, from `docs/spec/README.md`; `glossary.md` for the terms,
  `backlog.md` for what is not planned yet.
- **How the code works today:** `docs/as-built/`, one page per part, from `docs/as-built/README.md` (components, package
  boundaries).
- **Why, when it is hard to reverse:** `docs/adr/`, one short file per decision.
- **Rules of a package:** its README (`core/`, `api/`, `worker/`, `sdk/`, `harness/`, `web/`, `site/`,
  `deploy/temporal/`, `brand/pencil/`, `.fact/prompts/`, `.fact/workflows/`, `.fact/scorers/`,
  `builtin/.fact/workflows/`): read it before changing the package.
- **Naming:** `docs/guides/naming.md` before naming anything (a field, enum, column, config key, component, UI label):
  never the word `kind`, and never a bare `type`.
- **Dependencies:** `docs/guides/dependencies.md` before adding a tool, a package or a download anywhere (code, a test,
  a script, CI, an image).
- **Testing:** `docs/guides/testing.md`, fact's own testing rules, which add to the general ones.
- **Web UI:** `docs/design/README.md` before designing, planning or changing any UI in `web/`; `web/design/index.html`
  shows it rendered in both themes, the master mockup every screen in every state, and `tokens.json` is its source. The
  site has its own: `site/DESIGN.md`.
- **Site:** `docs/spec/site.md` and `docs/spec/landing-page.md` before planning or building anything on `sofact.dev`.
- **Brand and copy:** `docs/brand/voice.md` before writing or reviewing text humans read in the product or on the site:
  the landing page, public docs, blog, UI copy, notifications, fact[bot]'s fixed comments. The brandbook behind it is
  `docs/brand/README.md`.
- **Repository layout** (the full tree: `docs/guides/development.md`): `core/` (`fact.core`: settings, DB models,
  migrations, shared types), `api/` (FastAPI), `worker/` (Temporal workers and activities), `sdk/` (the step library
  project workflows import), `cli/` (the `fact` command), `harness/` (`fact-harness`, run in the sandbox), each with
  `src/fact/<name>/` and `tests/`; `web/` (the React UI), `site/` (sofact.dev), `scripts/`, `testing/` (shared test
  helpers), `docker/`, `deploy/` and `.railway/` (the hosted factory), `.fact/` (fact's own project config, workflows
  and prompts), `builtin/.fact/` (fact's built-in workflow: analysis), `.claude/` (Claude Code's settings).
- **Development:** `docs/guides/development.md` (prerequisites, repository layout, tech stack, fact's version) and
  `docs/guides/commands.md` (every command).
- **Running it:** `docs/guides/dogfooding.md` (fact on its own tasks: pinning, upgrading, stopping, what to do when a
  run goes wrong), `docs/guides/deploy.md` (the hosted factory, step by step).
- **Planning:** `docs/guides/planning.md`, where decisions are written and how a planning session publishes.
- **Dashboard links:** these ids are not secrets; link the exact page, so the person only clicks. The hosted factory's
  Supabase project is `https://supabase.com/dashboard/project/juugrbhsylzxssvmfrbs`: every Supabase link in a human
  task, issue or PR starts with it (`/settings/api-keys`, `/auth/smtp`), never the `/project/_/` placeholder. A Railway
  service's variables are `https://railway.com/project/4be40f54-a951-4add-963a-33af0675afd1/service/<service
  id>/variables?environmentId=493aaff1-d374-4b4a-b1f6-74a240513296`; `api` is `02b68c69-7b36-48d5-8a0c-e8c221588b0f`.
  Cloudflare's DNS is `https://dash.cloudflare.com/43ca24a78c1a6e1033f9022acf87efb9/sofact.dev/dns/records`. Never link
  a service's general dashboard instead. The other services' ids: `docs/guides/deploy-accounts.md`, The hosted factory's
  dashboards.
- **Issues:** `docs/guides/issues.md` before creating or editing one. Work is GitHub issues on `Kahncode/fact`, specced
  in the issue body: `fact:ready` issues are tasks the scheduler may start, so leaf issues are created `fact:ready`;
  never create an epic or parent issue without asking first, and ask whether it goes out `fact:planned` or `fact:ready`
  (the parent's label gates its sub-issues). Ideas and problems not yet planned are open issues labeled `fact:idea`.
