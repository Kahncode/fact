# fact

fact is a software factory: a service that turns tracker issues into reviewed GitHub PRs using coding agents, with Temporal running every workflow durably.

- Works on any git + GitHub project, including projects that span several repositories.
- Takes work from a task tracker (GitHub Issues first, Linear next) and has a planning loop that turns ideas into specs and issues.
- Workflows are code combining agents, deterministic tools and persistent data; they can change often without breaking runs in flight.
- Every step is inspectable: logs, agent transcript, wall time, human wait time, tokens and cost.
- Humans review in GitHub PRs; the UI follows progress and notifies you when something needs you.

## Running locally

Install the [Temporal CLI](https://docs.temporal.io/cli#install) so `temporal` is on your PATH, [git LFS](https://git-lfs.com), and Node.js 22 or later with pnpm (`corepack enable`; on Node.js 25 and later, `npm install -g corepack` first), then:

```
uv sync
pnpm --dir web install --frozen-lockfile
uv run fact dev
```

`fact dev` starts the Temporal dev server (UI at http://localhost:8233), the API, the worker and the web UI's Vite dev server (it prints the UI's URL, http://localhost:5173, which proxies `/api` to the API), prefixing each output line with the process name. They run detached, tracked in `<data_dir>/run/`, so restarting `fact dev` (or it crashing) leaves them running and the next `fact dev` adopts them; a second `fact dev` is refused. A child that exits is started again. Ctrl-C stops them all, and so does `uv run python -m fact.cli.ops shutdown` from another terminal (or with no `fact dev` running): it stops the workers, then the API, then Temporal and the Vite dev server, without waiting for runs to end; open runs stay in Temporal and carry on at the next `fact dev`. Once the API is up, `fact dev` also runs the task sync every 2 minutes, which keeps fact's copy of its tasks in the database current with GitHub (output in `<data_dir>/run/task-sync.log`). The UI's `/projects` page lists the projects the API knows about and registers new ones (New project).

fact is a web app: everything you do happens in the UI, and the `fact` command has only `dev` and `use`. The UI (`web/`) has the app shell (header with a project switcher, search and command box (`/` or Ctrl+K) and the unresolved-notifications badge, a project's tabs Home, Inbox, Tasks, Runs, Insights and Settings, live updates over `/api/v1/stream`), Home (what holds new runs, the inbox, the last 7 days' numbers, what is running and up next, for a project and across projects at `/`), the Inbox, the Tasks tab, the Runs list, the run page (graph, timeline, actions and each step's log and agent transcript, followed live), the Insights tab (project and per-workflow views), Settings, and the Projects list with New project; it is typed against `api/openapi.json` (`pnpm gen:api` regenerates the types). `pnpm test` runs the component tests and `pnpm e2e` the Playwright scenarios (one or more per page) against a seeded API; CI's `web` job runs both with lint, typecheck and build. `fact dev` refuses to start, saying what to run, when `pnpm` or `web/node_modules` is missing. The other web commands are in `AGENTS.md`.

A few developer operations work on the machine `fact dev` runs on and have no page in the UI: stopping the factory, cleaning or wiping its data, listing its versions and the dev scheduler switch. They are not part of `fact`: run them with `uv run python -m fact.cli.ops <command>` (`shutdown`, `cleanup`, `reset`, `versions`, `scheduler`; `--help` lists them).

## Letting fact work on itself

fact's own repository is its first project, so the running factory must not be the checkout an agent edits. Pin a version and run from it:

```
uv run fact use main
uv run fact dev --pinned
```

`fact use <ref>` checks the ref out (from `origin` when it exists there) as a separate copy under `<data_dir>/pinned/factory/<sha>` with its git LFS files, installs its dependencies and builds its UI into `web/dist` (`pnpm install --frozen-lockfile` and `pnpm build`; it fails up front when `git lfs` or `pnpm` is missing); `fact dev --pinned` runs the API and worker from that copy, the API serving that build, while still reading your `fact.yaml` and `.env`. To pick up merged changes, run `fact use main` again while `fact dev --pinned` runs: within 15 s it restarts the API from the new pin and starts a new worker generation next to the old ones. New runs start on the new generation; a run already going (waiting for review, say) ends on the worker of the generation that started it, which stops by itself once it has no open run. After a shutdown or a reboot, `fact dev --pinned` starts every generation that still has runs. `uv run python -m fact.cli.ops versions` shows where an upgrade stands: each generation (the current one marked), whether its worker runs, the open runs each version still holds, the pins no generation uses, and whether `origin/main` has moved past the current pin. See `docs/spec/14-dogfooding-and-safety.md` and `docs/ARCHITECTURE.md`.

Then everything happens in the UI (the URL `fact dev` prints): start a task with **Run now** on the project's Tasks tab, follow its run on the run page (each step's log and agent transcript live), answer its gates from the Inbox, and watch its PR merge from the run page. `AGENTS.md` (Dogfooding) walks the loop.

Old pins and drained versions pile up with each upgrade: `uv run python -m fact.cli.ops cleanup` removes those no running or draining generation uses (safe at any time), and the artifacts and step logs of every ended run, keeping their costs, with the containers and volumes those runs left in Docker; `--older-than 30d` limits that to runs that ended before then. Cleanup also removes the sandbox images no remaining version names; it never touches anything in Docker fact did not make. `uv run python -m fact.cli.ops reset` wipes the factory's data and fact's sandboxes in Docker to start from scratch (with `fact dev` stopped; GitHub labels stay). Each takes `--dry-run`.

## Starting a run

With `fact dev` running, open the project's Tasks tab in the UI (`/<project>/tasks`): it lists the open tasks as the tracker has them now (key, title, state, type, complexity, priority, last run, a link to the tracker), filtered by state, type and text. Each row and each task's page (`/<project>/tasks/<key>`: its body and acceptance criteria rendered read-only, labels, dependencies and what it blocks, parent and sub-issues, every run of it) has **Run now** and **Mark ready**. Run now starts the project's workflow for the task and opens the run's page (`/<project>/runs/<run id>`, linked from each row of the Runs page too); it is on only for a task marked ready with nothing blocking it (an ancestor not ready, a dependency not done) and no run going. Mark ready adds `fact:ready` to an issue (dropping `fact:planned`). Everything else about a task, editing included, happens in the tracker.

A project whose `.fact/project.yaml` sets `task_source.kind: github` takes its tasks from GitHub issues (it needs the GitHub App, below); fact's own work is GitHub issues on `Kahncode/fact`. A `files` source reads its tasks from the project's default branch on `origin` (not your working tree). The UI's Runs page, at `/runs` and in each project's Runs tab, lists every run, in progress first. A run's page shows its task (linked to the tracker), its status and why it waits (the open gate, a review, or the usage limit until a time), its PRs, who started it, its workflow and build, its times (machine time and human wait), its cost and tokens (a cost Claude Code never reported is counted apart, never $0), the classification and assumptions, and a timeline of every step attempt: one row per stage, a loop showing as repeated bars, waits hatched and long waits shortened. Clicking a bar opens its side panel, a tab per attempt, with its status, timings, harness and model, cost, outputs and log links, and for a gate its question with Approve and Reject.

An agent session that hits the Claude usage limit does not fail the run: the run waits until the limit resets (its page shows `Waiting: usage limit until <time> UTC`), however long that is, then resumes the same session. See `docs/spec/10-observability.md`.

When a run waits for you, answer its gate in the UI's Inbox (open the item, then approve or reject it with a note) or on the run page; **Add instruction** on the run page sends instructions to its next agent session (a running session is not interrupted; the text shows queued until a session takes it).

To restart a task on newer code, stop its run with **Stop** on its page (it asks why; the reason goes into the handoff note), then start the task again with **Run now** on its Tasks page.

The stopped run ends `stopped`: it leaves a handoff note (the reason, the last stage reached, the last commit pushed in each repository, the PR links, each agent session's summary), removes its workspace and keeps its branch and PR on GitHub. The next run starts from that branch, reuses the PR and gets the note in its prompts. No commit is lost: each step that writes pushes the task branch when it ends (a checkpoint), a stopped one included; only what a session left uncommitted is.

A run whose worker version no worker runs anymore never handles a stop. **Stop** with "Terminate at once" ticked ends it at once: it terminates the workflow in Temporal and records the run `stopped` (reason `forced`), holding the task as a stopped run does, but writes no handoff note and leaves the workspace on disk (`<data_dir>/workspaces/<run id>`; `python -m fact.cli.ops cleanup` removes it).

A project can require you to approve each task's plan before work starts: set `require_plan_approval` in its `.fact/project.yaml` (default true), or in a task's front matter to override it. The run then waits at an `approve_plan` gate; rejecting it ends the run `stopped`. fact's own project turns this off, since labelling an issue `fact:ready` already approves it.

To see what needs you, check your inbox. A run notifies you when it waits at a gate, when its PRs are ready for review, when it fails or gives up, when it ends with nothing to do (a warning), and when it pauses on the Claude usage limit. A run you started yourself also tells you when it finishes; a run the scheduler started does not, when it ended well:

They are in each project's Inbox tab in the UI (`/<project>/inbox`): what waits on you, grouped by run and day, each with its action inline (approve or reject a gate, open the PRs, open the run), and a History filter for everything. While the UI is open, each new one also shows as a desktop notification; clicking it opens the item (on Home when it belongs to no project).

## Letting fact pick up work

Instead of starting each task by hand, keep `fact dev` running: the scheduler is on (unless you turned it off) and runs every ready task. Home's "Up next" shows what it starts next. In dev, a developer can check it, or stop and resume it:

```
uv run python -m fact.cli.ops scheduler status
uv run python -m fact.cli.ops scheduler off
uv run python -m fact.cli.ops scheduler on
```

It starts the open issues labelled `fact:ready` (or, for a project using task files, the tasks marked `status: ready` on the default branch) whose dependencies are done, shallowest dependencies first, at most `runner_pool.max_concurrent_runs` runs at once per project (default 2, in its `.fact/project.yaml`).

- A sub-issue starts only when it and every parent above it are labelled `fact:ready`, so a plan under a `fact:planned` parent waits until you set the parent `fact:ready`. A parent waits for its open sub-issues; once none is left open, a parent with a work type (`type:feature`, `bug`, `chore`, `incident`) runs as that type and one without is closed as completed without a run (`type:epic` is for people; fact ignores it). Run now is off for an issue whose parent is not ready.
- An issue the scheduler will not start until you act carries `fact:needs-human` (next to `fact:ready`), with a comment and a `task_held` notification (in the Inbox) saying why: its run stopped, needs you, ended with its PR open, or its PR was closed, or its runs failed 3 times in a row (`concurrency.max_failed_runs`). Remove the label, or start it with Run now, which removes it first and resets the failure count. A failed run below the cap is retried. A file task whose last run ended any way but failed is never restarted by the scheduler.
- It leaves part of your Claude subscription to you: while a usage window is at 90% or more (five-hour) or 95% or more (weekly), it starts no new run (`claude.reserve` in `fact.yaml`; `claude.usage_gate: false` turns this off, and it is off when `ANTHROPIC_API_KEY` is set). It reads usage from your local Claude Code login only when a task would start. Runs already going are not touched.
- `scheduler status` shows what the scheduler would start next, why the others wait, and the usage it last read with each window's reset time. `scheduler run-next` starts the next ready task of each project now, even while the scheduler is off.
- To stop new runs of one project, use **Pause project** on its Settings tab (`POST /api/v1/projects/<name>/pause`, `/resume` to undo); its Home shows a banner while it is paused. Runs already going continue, Run now still starts a task by hand, and `scheduler status` shows its tasks waiting as `paused`.
- On Windows, the worker keeps the PC from sleeping while a run is active (`worker.keep_awake`).

Nothing ticks: the API starts the next ready task (`start_next`, from its copy of the tasks) when a run ends, when a task changes, and at the end of each task sync pass (every 2 minutes under `fact dev`). In dev (`env` `local`, `test` or `dev`) it is on on a fresh database; `python -m fact.cli.ops scheduler off` stops it until `scheduler on`, across API restarts. Elsewhere there is no switch. Check `scheduler status` (or Home's Up next) before leaving it on: tasks whose past runs failed are retried. See `docs/ARCHITECTURE.md`.

## Workspaces

Each run works in its own git clones under `<data_dir>/workspaces/<run_id>` (`data_dir` defaults to `~/.fact`). The workspace is removed once the run's PR is merged or closed, or the run is stopped; a run that fails or needs you (including red CI on an open PR) leaves it in place, with its branch (its commits are already pushed by the checkpoints), until you delete the folder. See `docs/spec/09-runners-and-harnesses.md`.

## GitHub App

fact works on GitHub as its own App (setup in `docs/spec/12-integrations.md`). Put `FACT_GITHUB_APP_ID` and `FACT_GITHUB_APP_PRIVATE_KEY_PATH` in `.env`, then check access from a project's Settings tab in the UI: **Check GitHub access** shows the App and, for each of the project's repositories, the installation and the token expiry (never the token), or a readable error (`POST /api/v1/projects/{name}/github/check`). With the App configured, the worker commits as `fact[bot]`, pushes each run's branch and opens its PR as the App; without it, commits use `commit_author_name`/`commit_author_email` and opening a PR fails (see `worker/README.md`).

To set up a project's task repository, **Sync labels** on its Settings tab (`POST /api/v1/projects/{name}/labels/sync`) creates the labels fact uses (`fact:*`, `type:*`, `complexity:*`, `priority:*`) and fixes the colour and description of existing ones. It shows what changed and never deletes a label. fact picks up open issues labelled `fact:ready`; their `type:*` and `complexity:*` labels, an "Acceptance criteria" checklist and blocked-by links or `Depends on #n` lines become the task (see `docs/spec/12-integrations.md`). While a run works on an issue, fact labels it `fact:running` (and `fact:needs-human` while a gate waits for you), comments with the run and PR links, and closes the issue once the PR merges. A run that ends needing you (stopped, needs a person, PR open or closed) labels it `fact:needs-human` and comments why; a failed run says nothing until the failure cap holds the issue.

## The API

Run it alone with `uv run python -m fact.api`. It serves on the host and port from `fact.yaml`, applies DB migrations on startup and imports, once, the projects `fact.yaml` still lists (deprecated) into the project registry in the database. Check it with `GET /health`; list projects with `GET /api/v1/projects`, register one with `POST /api/v1/projects` (the GitHub App must reach its home repository and its `.fact/project.yaml` must parse; `paused: true` registers it paused), check a home without registering it with `POST /api/v1/projects/check` (it says whether App access or the config is missing), list the repositories the App reaches with `GET /api/v1/github/repositories` and read one, with its `.fact/project.yaml` settings, with `GET /api/v1/projects/{name}`. Runs are started with `POST /api/v1/runs/start`; runs and steps are recorded through `/api/v1/runs` and `/api/v1/steps/{id}`. Gates are answered with `POST /api/v1/runs/{id}/gates/{gate_id}`, instructions sent with `POST /api/v1/runs/{id}/instructions`, a run's live state read with `GET /api/v1/runs/{id}/status`, and a run stopped with `POST /api/v1/runs/{id}/stop`. Notifications are created with `POST /api/v1/notifications` (one per `dedupe_key`), listed with `GET /api/v1/notifications?unread=true`, read singly with `GET /api/v1/notifications/{id}` and marked read with `POST /api/v1/notifications/{id}/read`. The scheduler starts the next task of each project once with `POST /api/v1/scheduler/run-next`, is described with `GET /api/v1/scheduler` and, in dev only, turned on and off with `POST /api/v1/scheduler/on` and `/off`; `GET /api/v1/scheduler/preview` shows what it would start (see `api/README.md`). Agent steps record the Claude usage windows they see with `PUT /api/v1/usage/claude`; `GET /api/v1/usage` lists them. Open pages follow changes over SSE: `GET /api/v1/stream` sends a hint for each changed run, step, notification or project, and `GET /api/v1/steps/{id}/output/{log|transcript}/stream` follows a step's output as it is written (see `api/README.md`).

A published route or field never changes: `api/openapi.json` is the committed OpenAPI schema, and a test fails when the live API removes or changes anything in it, or adds something until you regenerate it with `uv run python scripts/openapi_snapshot.py` (then `pnpm gen:api` in `web/`, or CI fails on the stale UI types).

Every response carries an `X-Request-ID` header (send your own to propagate it), and each request produces one `request_completed` log line. Set `FACT_LOG_LEVEL` to override the log level (default DEBUG locally, INFO in `test` and `prod`); see `docs/ARCHITECTURE.md` for logging details.

## Workflows

A project's workflows are Python classes in its `.fact/workflows/`, built on `FactWorkflow` from `fact.sdk`. fact's own `Standard` workflow (`.fact/workflows/standard.py`) prepares a workspace, runs an implement session, loops lint and test with fix sessions until green, has an agent review the change against the task (and address its findings), then runs a learn session that updates the repository's docs and writes the PR title and summary, marks the task done and opens the PR (the `ChangeSet` step). The PR description is the project's: fact fills `.fact/templates/pr_body.md` (or its default template) and adds only a review section, a footer with the issue and run links, and the cost comment. A failed learn session does not fail the run: the PR opens with the implement session's text. It then waits for the PR's CI; a failing job's log goes to a fix session whose commit is pushed to the same PR, up to two times. Only when GitHub reports the PR as conflicting with its base branch, or refuses the merge as out of date, does the run merge the base into its branch (an agent resolves any conflicts), push and wait for CI again. When the checks or CI stay red after their fix sessions, the run does not end: it opens a gate and waits for a person, for as long as it takes and at no cost. Approving runs that loop again (extra instructions sent to the run reach its next fix sessions); rejecting ends the run needing you, with no PR for red checks and the PR open for red CI. Once CI is green, fact classifies the change set: one routed `auto_merge` (labelled `fact:auto-merge`) in a project with `auto_merge: true` is merged by fact itself with the project's `merge_method`, and the run ends `merged` without notifying you; one that needs a review (`fact:needs-review`, also when auto-merge is off or GitHub refuses the merge) notifies you that the PR is ready, with the reasons, and the run waits (shown as waiting for review) until you merge or close it, then ends `merged` or `closed`. When the run ends, however it ends (stopped and failed included), a cost comment on each PR it opened shows time, tokens and cost per step, including time spent waiting for you. You get a notification (in the Inbox) when a gate opens, when the PR is ready, and when the run ends.

A project can add its own step types as `Script` steps: a command in its repository (any language), declared with typed input and output models, which runs in the run's workspace and talks to fact through files and its exit code (the step protocol, `worker/README.md`).

The worker loads each registered project's workflows from the latest commit on its home repository's default branch and pins every run to that version, so a run finishes on the code it started with. A merged change to `.fact/` takes effect without a restart: within 30 s the running worker loads the new version next to the old one, new runs start on it and runs in flight finish on theirs. A run whose version no worker serves any more cannot handle a plain stop: stop it with "Terminate at once" ticked on its run page and delete its workspace folder by hand. See `.fact/workflows/README.md` and `worker/README.md`.

fact has one version (`0.5.0`, in the root `pyproject.toml`; before 1.0 a breaking change moves the minor). Each project's `.fact/project.yaml` must say which fact versions it works with, such as `fact: "~0.5"`. The worker refuses a project whose range excludes the running version: it logs the error, sends an `error` notification (in the Inbox) and keeps serving every other project, while the scheduler holds that project's tasks (`incompatible` in `python -m fact.cli.ops scheduler status`) and Run now refuses them. `sdk/api-snapshot.json` records what fact promises projects (the public `fact.sdk` API and the `project.yaml` schema); a test fails when it changes without the version moving, and `uv run python scripts/sdk_snapshot.py` regenerates it once the version has moved. A run's page shows its build and fact version and config version (the git tree hash of `.fact/`). See `docs/spec/06-workflow-authoring.md`, Versions.

`python -m fact.sdk.check .fact` (also `fact-check`) checks a project's `.fact/` against fact: the `fact` range, that the workflows import and use only `fact.sdk`'s public names (never `temporalio` or `fact.core`), that their manifest derives, that every prompt and script they name exists and that their step declarations are valid. A project runs it in CI with `uses: Kahncode/fact/.github/actions/check@main` (fact `main` through `uvx`); a run whose change touches `.fact/` runs it among its checks; and the worker refuses a version that fails it, like an incompatible one. See `docs/spec/06-workflow-authoring.md`, Checking a project's workflows.

## Documentation

- **Design:** `docs/spec/`, one file per section, starting from `docs/spec/README.md`.
- **Architecture:** `docs/ARCHITECTURE.md`, index of components and what exists in code today.
- **Work:** GitHub issues on `Kahncode/fact`. `tasks/backlog.md` holds ideas not yet planned; `tasks/README.md` describes the task-file format for projects that use files.

