# Backlog

Ideas and problems that are not yet tasks. Planning turns them into task files (or, after M2, issues).

## Human actions

Some steps can only be done by a person: downloading the GitHub App private key, installing the App on a repository, installing the Temporal CLI, logging Claude Code in, approving a permission. Tasks list them in `human_actions`, but fact has no way yet to ask for them and track them.

Needs a design for:
- how a workflow or task declares a human action, and blocks on it;
- how the person is asked (inbox, notification);
- how they confirm it is done, and how fact checks it where it can (for example, the key file exists and a token can be minted);
- reminders when a request waits too long.

It probably builds on the gate and notification work in M2 (M2-01 to M2-03).

## Workspaces

- Only a stopped run writes a handoff note. With checkpoints, a run that ended `failed` or `needs_human` also leaves unfinished commits on the task branch, and the next run gets no note saying what they are. Write the note on those ends too (the last stage reached, each agent step's summary, the last pushed commit).
- Workspaces of runs that did not open their PR (failed, needs_human, canceled) stay in `workspaces_dir` forever. Add `fact workspaces prune`: list them with their run status and remove the ones a person picks. A left-behind workspace no longer blocks its task (the next run clones afresh on the same branch), so this is only about disk space.
- `fact cleanup` does not prune Docker's build cache of sandbox builds: its records carry no label, and `docker builder prune` would also remove other builds' cache. Build sandboxes on a `docker buildx` builder only fact uses (worker `sandboxes._build`, `--load`) and prune only that builder in `fact cleanup` (and remove it in `fact reset`).

## Workflow routing

Not for a long time (decided 29 Nov 2026): keep `serves` and `workflows.default` as built, add or remove nothing. Design it once projects run several workflows with different outputs; the questions are in `docs/spec/17-future-ideas.md`, Workflow routing. Settings shows routing as it is.

## Restart survival (audit, 27 Nov 2026)

An audit against the restart rule in `AGENTS.md` (runs survive a restart; no in-process state a run depends on) found these; the runner locks and steps left `running` are fixed, these remain:

- Agent or shell processes outliving a hard-killed worker (no Job Object / `PR_SET_PDEATHSIG`): the heartbeat-timeout resume can start a second `claude --resume` in the same worktree. Fix: a Job Object with `KILL_ON_JOB_CLOSE`, or a PID file the next attempt kills first.
- Over the 300-line limit: `worker/tests/test_agent_step.py` (413), `worker/tests/test_local_worktree_runner.py` (315).

## GitHub Issues source

- `type:incident` maps to task type `bug` (M2-09): `TaskType` has no `incident`, so an incident runs the bug workflow. Add the type if incidents need their own workflow.
- Duplicate comments (M2-11 follow-up): a retried `report_status` or a resumed run can post the same comment again (for example the PR links after a restart). Tag each comment with a hidden `<!-- fact:run:<id>:<event> -->` marker and skip the post when the issue already has it.
- Nothing calls `write_context` yet (M2-11 follow-up): decide what context the factory writes into the issue body, and whether the reader should strip the context section from `Task.body` and the acceptance criteria.
- `report_status` treats every GitHub 4xx but 429 as permanent (M2-11 follow-up), so a 403 secondary rate limit is not retried and the event is lost; detect it (`retry-after`, `x-ratelimit-remaining: 0`) and retry.

## Untrusted input (public repos)

Safe today because only the owner has triage access and sets `fact:ready` by hand. Before other people can reach a project (a public repo with contributors, issues filed by outsiders), close these:

- Issue author edits after ready: anyone can edit an issue they opened, and `GitHubIssuesSource` reads the body (and its `Depends on #n` lines) at every sync and start, so an outsider's issue labeled `fact:ready` can be rewritten into a prompt injection afterwards. Start only issues whose author is trusted (`author_association` in `OWNER`, `MEMBER`, `COLLABORATOR`, or a repo permission check), and freeze the body at the first start (hash or `updated_at`): an edit by someone without triage access holds the issue with `fact:needs-human`.
- Comments reaching prompts: the planned gate answers on the issue, PR comments mentioning the App and review rounds would feed any GitHub user's text to an agent. Filter by commenter permission before a comment enters a prompt; write the rule into specs 07 and 12 before building them.
- Auto-merge of sensitive paths: an injection can aim for an `auto_merge` classification, and `fact dev --follow main` then deploys it. Force `human_review` through `classify` globs for `worker/`, `sdk/`, `core/`, `.fact/workflows/`, `.claude/hooks/`, `.github/`, at least until the Docker runner isolates agents.
- Never add an issue template whose `labels:` applies `fact:ready` (a template applies it for anyone). Set Actions to require approval for all outside contributors' workflow runs, and keep CI off `pull_request_target`.

## Roadmap

The milestones live here, and only here. v0 is done when the factory has shipped one of its own GitHub issues end to end, and your only touches were answering the planner, approving the plan and merging the PR.

- M0 Skeleton, M1 First run, M2 Issues and gates: done.
- M3 Classify and auto-merge.
- M4 UI: the web app covers everything a person does.
The order below is the order we build them in (reorganized 29 Nov 2026: the planner and serverless runners come before organizations).

- M5 Cloud, M5.3 Run queue and M5.4 Hands-off upgrades: done (`docs/spec/19-cloud.md`, `docs/spec/10-observability.md` Run queue). Later for the run queue: a limit on waiting runs, so open PRs and gates do not outgrow the people reviewing them.
- M6 Planner (`docs/spec/08-planning.md`, The planner): done (epic #315). Follow-ups: talking a gate through, AI edit in Settings, onboarding's `configure` on the interactive step, the MCP server, unattended planning, a ruleset for the direct push, the spec out of the repository.
- M7 Serverless compute for runners (`## Distributed runs` below). Docker runner, even for local development, ideally.
- M8 Access (planned 2 Dec 2026, `docs/spec/16-decisions.md`, Access comes from GitHub, one way): a person's role on a project comes from their GitHub permission on its home repository, stored in our database and read from there; organizations are two rows (`_factory`, `default`) with no UI; no teams, no role UI, no invites. Tasks, in order:
  1. System names start with `_`: rename `factory` to `_factory` everywhere (the spec too) and refuse a leading `_` in names a person chooses (onboarding strips it from the suggested name).
  2. `organizations` and `projects.organization_id` replace `projects.internal`; a local environment's registered projects belong to `_factory`.
  3. `users` (GitHub sign-in on dashboard-made accounts, sign-ups stay off, a cookie only for an account with a role or the admin flag; admins also by email link) and `project_access` filled at sign-in, by `member`, `membership` and `team` webhooks and a background refresh, failing closed past the maximum age; first check which App permissions and events those need.
  4. `can` and `listed` over it in every policy: Home, Inbox, notifications and the stream scoped to the person's projects, a factory admin reaching others by link; registering a project requires `admin` on its home repository.
  5. An `actor` (the user id) on every action, and `via: factory_admin` on an admin's action on a project they have no role on: the audit log.
- M8.5 Harness accounts and organization config (split from M8, 2 Dec 2026; `## Organizations: harness accounts and config` below): the account store, then the organization's config repository.
- M9 The site and the self-updating landing page (`docs/spec/20-site.md`, epic of 1 Dec 2026): `site/` on Cloudflare Pages, the landing page, signup and privacy, the page rewriting itself for minor releases. Stretch: generated logos on a schedule (#72). Still to plan: the features page, the docs site (Redoc, generated SDK reference, docs for agents), the final copy (`20-site.md`, Open for the next planning session).
- M10 Billing for third party users, also billing for my clients when I run projects on their behalf inside of sofact.
- M11 `@fact` comment trigger, multi-repo change sets.
- M12 Hardening: Codex harness, budgets that pause runs.
- Scheduled tasks (planned 30 Nov 2026, `docs/spec/12-integrations.md`, Scheduled tasks): recurring agentic tasks declared in `.fact/schedules/`, internal tasks fired by Temporal Schedules into `start_next`. Its own epic, no dependency on another milestone, can start now.
- Linear task source: in the spec, not yet scheduled.
- v0.1: a second runner pool.
- v0.2: scoring and benchmarks: LLM-judge scorers on every run, and a set of past issues replayed against a new version of fact (prompts, workflows, models) to show whether it is better before it is adopted.

## Ideas

- **Suspend a project** (1 Dec 2026, from the delete design): hide a project and load or schedule nothing of it while keeping its runs, costs and history, then resume it later. Deleting a project is a hard delete for now (`docs/spec/16-decisions.md`, Deleting a project).

- **Foreign pushes while a PR waits for review**: a PR head that none of the run's pushes left (someone took the branch over) ends the run `needs_human` only when fact acts on a review (`ChangeSetFlow.own_head`). The review wait could report such a head as its own event, so the run ends as soon as it happens rather than at the next review.

- Evaluate Temporal's Claude Agent SDK plugin against the subprocess harness (the spec says during M1; it's not blocking, so it lives here until someone needs it).
- Validate `.fact/` changes on the PR that makes them.

- `database_url` builds the SQLite URL by string interpolation; a `data_dir` containing `?` or `#` is misparsed. Use `URL.create` and add a test with such a path (found in M0-05 review).

- `GET /api/v1/runs` has no pagination (limit/offset); add before run lists grow (found in M1-03 review).
- Run totals are recomputed read-then-write; concurrent step finishes could lose an update on Postgres. Lock the run row or use one `UPDATE ... SELECT sum` when moving off SQLite (M1-03 review).

- Artifact API (from M1-04 review): no upload size limit (return 413) and no auth on `PUT`/`GET /api/v1/artifacts/*`; add both before the API is exposed beyond localhost. Sweep stale files in `<artifacts>/.tmp/` at startup.

- Worker tests import `fact.api` but `fact-api` is not a declared dev dependency of `worker`; add a dev group to `worker/pyproject.toml` (found in M1-05 review).
- `StepReporter` default log dir is under the system temp dir; take it from `data_dir` once workers read settings. Retried `POST`s are not idempotent (M1-05 review).

- Local runner (M1-06 review): on Windows, descendants of an already-exited leader survive `taskkill /T`; use a Job Object if it matters.


  - **Sessions:** agent sessions should run on the long-lived `setup-token` token (passed to the harness as `CLAUDE_CODE_OAUTH_TOKEN`), not the CLI login under `HOME`/`USERPROFILE`, so a session can run on a remote machine with no interactive login. Today no `env` reaches the harness (worker README), so this needs a credential setting and the harness to forward it.
  - **Several accounts:** a credential pool with fallback, for example a proxy like [dario](https://github.com/askalf/dario), so a session moves to another account's credentials when one hits its limit. Evaluate before designing the pool ourselves.
  - **Usage:** M2-14 reads usage with the local Claude Code login only. For a remote worker, the orchestrator checks usage itself with OAuth credentials that carry the profile scope, holding the refresh token and refreshing the access token on its own, instead of reading the token the Claude Code CLI stores and refreshes (`read_cli_token`). With a pool, it checks each account's windows.

- `fact dev` (M0-10): the live check on Windows stopped it with Ctrl-Break sent to its process group, not an interactive console Ctrl-C; confirm Ctrl-C in a real terminal once.
- Claude Code harness (M1-08 review): `ClaudeCodeHarness.run` writes and flushes the transcript synchronously per line and calls `on_message` synchronously; when M1-09 wraps it in an async activity, move writes to `asyncio.to_thread` or batch flushes so heartbeats are not delayed by huge lines. The stderr grace timeout path has no test. The `.cmd`/`.bat` metacharacter check is only unit-tested (no real npm `claude.cmd` run). M1-08 was also committed on `feat/claude-usage`, not `main`.
- Agent step (M1-09 review): the harness inherits the worker's environment, so a Claude Code login under `HOME`/`USERPROFILE` works and an inherited `ANTHROPIC_API_KEY` wins over it (API billing). `step_defaults.*.timeout_minutes` is not applied by anything yet; the SDK step helpers (M1-12) should set it as the activity's start-to-close timeout. Prompts render from the run's branch, so an `implement` agent can rewrite the next step's prompt; consider reading them from the default branch once fact runs untrusted projects, and refusing symlinked prompt files. M1-09 was run with `status: planned` (invoked explicitly) and committed on `feat/claude-usage`, not `main`, since `main` lacks M1-07 and M1-08.
- GitHub App (M1-10): the live check now passes (App installed on Kahncode). Review leftovers: `GitHubApp` reads response fields directly, so a malformed 2xx body raises `KeyError` (the CLI catches it; callers in M1-11 should too, or `app.py` should raise `GitHubError`); in `local`/`test`, `ConsoleRenderer` with `rich` installed shows locals in tracebacks, so a `log.exception` raised inside `installation_token` could print the token body; pass `RichTracebackFormatter(show_locals=False)` (pre-existing in `fact.core.logging`). A 403 from a rate limit gets the generic hint; check `x-ratelimit-remaining`. `bot_identity` uses the unauthenticated `/users` endpoint (60 requests an hour per IP), so keep one `GitHubApp` per worker. GitHub Enterprise Server noreply emails are not supported. `.env.example` was not updated (the agent can't read it); add `FACT_GITHUB_APP_ID` and `FACT_GITHUB_APP_PRIVATE_KEY_PATH` if they're missing. M1-10 was also committed on `feat/claude-usage`, not `main`; the follow-up commit that closed the task is on the same branch.
- Open change set (M1-11 review): the push still runs inside the agent-writable worktree; only credential helpers and askpass are overridden; the user's git config and hooks apply, so a global `url.*.insteadOf` (for example to SSH) redirects the push away from the token. Push from a control-owned clone or bundle once the sandbox becomes a container. A 422 "A pull request already exists" after a lost create response is treated as non-retryable; re-run `find_open_pr` instead. Non-fast-forward pushes are retried like network errors. `default_branch` is compared to the branch exactly (case-sensitive). The fix for `core.bare` in the mirror (worktrees could not `git add`/`commit`) shipped with M1-11. M1-11 was also committed on `feat/claude-usage`, not `main`.
- Workflow base class (M1-12 review): shell steps retry infrastructure errors (`INFRA_RETRY`) but report the workflow's `spec.attempt`, so a Temporal retry of the same check collides on `uq_steps_run_stage_attempt` (the reporter swallows the 409 and the retry is not recorded, and its local log overwrites the first try's); make the reported attempt unique per Temporal retry or let the reporter reopen the step. A canceled run (`asyncio.CancelledError`) is not recorded as finished; record `abandoned` once drop/cancel exists (M2). `mark_task_done` runs `git add`/`commit` in the agent-writable worktree: signing is disabled, and the user's git config and the repository's hooks apply; commit from a control-owned clone once the sandbox is a container. `mark_task_done` and `record_run_*` are logged, not reported as steps. Nothing fills `RunInput.limits` from `step_defaults` yet: the starter (M1-14) should. The `rich` passthrough in the test sandbox was needed for failure tracebacks; M1-13's real sandbox config should pass it through too. M1-12 was run with `status: planned` (invoked explicitly) and committed on `feat/claude-usage`, not `main`.
- Worker versions (M1-13 review): the factory part of the version id is `HEAD` only, so a dirty working tree under `fact dev` gets the same build id as the clean commit, and a factory that is not a git checkout is always `unknown`; consider a `-dirty` marker or the installed package version. After a restart on new code, runs pinned to the old version wait with no warning: have `fact dev` (or the worker) report pinned runs still open on older versions.
- Agent resume (PR #4 follow-up): when a worker dies outright, its `agent_step` row stays `running` forever (only a graceful shutdown finishes it as `failed_error`); the resumed attempt is a new row. Mark orphaned running steps when their activity times out. Resume also assumes the Claude Code session store (`~/.claude/projects/...`) is on the machine that resumes, true for `local-worktree` only; the Docker runner must persist it with the workspace.
- Learn stage (M1-18): the `learn` session commits doc updates after the last lint/test round, so a doc change that breaks a test (such as the task-folder validation) reaches the PR unchecked; M1-19's CI fix loop catches it, or run the checks once more after `learn` if it bites. With several repositories, `learn.md` asks the agent to write one `pr.json` itself; untested until a multi-repo project runs. M1-18's own acceptance criterion 3 (its PR title comes from the agent) can only be confirmed when fact runs a task with the new pinned version. `worker/tests/test_standard_workflow.py` was split into `standard_harness.py` + review and learn test files to get under 300 lines (a ~220-line move, done without asking in the unattended run). M1-18 was run with `status: planned` (invoked explicitly).
- Step reporting is not idempotent across Temporal activity retries: a retried attempt of a shell, open_pr or wait_for_ci step re-POSTs the same (run, stage, attempt), gets 409, and goes unreported (the first row stays running). Make step creation return or reuse the existing unfinished step.

- **Issue branch names across repositories (from M2-08 review; settled in M2-09, unattended).** A project reads issues from exactly one repository (`task_source.repo`), so `fact/gh-<n>` is unique within it; issues of other repositories are only read as dependencies, never run by that project. Revisit (put the repository in the branch name) if a project ever takes tasks from several repositories.

## Test suite

- **Orphaned test processes on Windows.** Windows has no SIGALRM, so pytest-timeout uses its `thread` method: on a hang it dumps every thread's stack and calls `os._exit`, so fixture teardown never runs and the session aborts. The Temporal test servers (`temporal-test-server-sdk-*`, started by `WorkflowEnvironment.start_time_skipping`/`start_local`) and the pytest python process under `uv run` keep running; killing the run from outside (`timeout`, closing the shell) kills `uv` but not its python child or the servers. Orphans pile up, hold memory and ports, and slow later runs. Fix so they die with the run on Windows. Ideas: put the pytest process (or each started server and subprocess) in a Job Object with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`; or a session-level guard in the root or package conftest that kills the started server children at exit.
- Linux (CI) and macOS are not affected: pytest-timeout defaults to its `signal` method wherever SIGALRM exists (`DEFAULT_METHOD = "signal" if HAVE_SIGALRM else "thread"`), which raises inside the hung test, so its teardown runs, only that test fails and the run goes on. Keep `timeout_method` unset in `pyproject.toml` so this per-OS default holds.

## Web presence

- **Self-generating public docs.** Public docs on `sofact.dev/docs/` (useful to client agents writing a project's `.fact/` config) regenerated by a scheduled task when the SDK snapshot changes; the plan is in `docs/spec/20-site.md` (Docs). The landing page's own self-update is in the M9 epic.
- **Landing page, first version.** Planned 1 Dec 2026: `docs/spec/20-site.md`, the epic and its tasks on GitHub.
- **Read-only public instance.** A public fact instance anyone can open without an account, showing fact building itself: projects, tasks, runs, the run page with logs and transcripts, the Inbox, Insights. Every action is disabled (Run now, Mark ready, Stop, Approve, Reject, Add instruction, settings edits, New project). It is the landing page's main proof and call to action ("See it for yourself", `docs/brand/modules/20_positioning.md`). Needs: an anonymous read-only auth class in the API (deny by default stays: every write route refuses it), what it must hide (secrets in logs and transcripts, private projects, cost detail if any), rate limits, and whether it is the hosted instance itself or a mirror. A guided tour of the widgets can come later. Its pages need stable, linkable URLs: every feature section of the landing page ends with "See it for yourself" linking to the page of the instance that shows it (`docs/brand/voice.md`), and the self-generating landing page picks those links itself.

## Experimental-use waiver at sign-in

Before a person first uses fact (hosted or self-hosted), they accept a waiver, almost verbatim: "I understand that this is experimental, that this can create irreparable damages, and that sofact.dev or the maintainers of the fact project cannot be held liable for any damages resulting from the use of this." Why: the maintainer is one person and cannot insure anything; the brand says the risk out loud (`docs/brand/modules/10_purpose-why.md`, Q5). Needs: where it shows (sign-in, `fact dev`'s first link), how acceptance is recorded per account, re-acceptance when the text changes, and a legal read of the wording.

## Notifications

- Address notifications to a person (the one who started the run, or the assignee) instead of the whole project, once user accounts exist.
- Per-user notification preferences, reminders, quiet hours, Slack and Discord (spec `11-ui-and-notifications.md`).

## Insights ideas (from Warp Factories and Factory, `docs/research/2026-11-software-factory-ux.md`)

- Autonomy: share of merged PRs with no human code push (Warp); autonomy ratio avg/p50/p90 (Factory).
- PR cycle time, median per stage (kickoff → PR, first review, merge).
- Cost per PR: median, by PR size (S/M/L/XL at 100/500/1,000 changed lines), most expensive PRs, split by cost source.
- Opened vs merged PRs over time; run breakdown by workflow, status, trigger and model.
- Spend by who triggered the run; tokens and cost per model per day.
- Tool calls, skills, MCP and hook usage per session; user turns per session.
- Files created/edited by language, commits and PRs created per day.
- Scorer cards (LLM judge per run) and benchmark suites replaying past tasks against new factory versions (spec v0.2).
- Self-improvement: follow-up runs that open PRs on fact's own workflows and prompts, listing the regressions they address.
- Usage windows over time, with alerts at 80% and 100%.
- Insights per organization, once organizations exist.
- Changes on the workflow charts: a workflow's version is the shape of its stage graph, so fact releases and `.fact/` edits (prompts, config) do not split its stats. Mark them on the duration charts as small ticks along the time axis, named on hover (the release, the config commit), so a change in duration lines up with what caused it. Before 1.0 fact releases several minor versions a week, too many to split on; once they slow down, a minor release could split the stats too.
- Split a workflow's insights by experiment variant (`runs.experiments`): two prompts compared side by side within one version, on runs of the same period.

## Distributed runs (M7)

The SDK refactor (27 Nov 2026) builds only the seam for this: a workspace handle names the queue its runner polls, and steps reach the workspace through that handle. Not built:
- Self-contained runners: a runner worker on its own infrastructure, polling its own queue, reaching the factory only through the API and the artifact store.
- Workspace recovery: when a runner disappears (its queue is no longer polled, so a timeout fires), prepare the workspace again on another runner from the pushed branches and carry on with the same run.
- Several named workspaces in one run, each on its own runner.
- Work-in-progress refs: push to `refs/fact/<run>/wip` after each step that commits, so a lost machine loses no commits.


## Claude Code session variables leak into agent sessions

A worker started from inside a Claude Code session (a person or an agent running `fact dev` from Claude Code) inherits that session's variables, and the harness passes the worker's whole environment to every agent session (`fact.worker.runners.process.build_env`): `CLAUDECODE`, `CLAUDE_CODE_ENTRYPOINT`, `CLAUDE_CODE_SESSION_ID`, `CLAUDE_PID`, `CLAUDE_CODE_CHILD_SESSION`, `CLAUDE_CODE_MESSAGING_SOCKET`/`_TOKEN`, `CLAUDE_CODE_SSE_PORT` and more. An agent session may then believe it is a child of that session, talk to its socket or report its entrypoint. The harness should start Claude Code without the variables of the session that launched the worker (the experiments issue only clears `CLAUDE_CODE_ENTRYPOINT`).

## GitHub events without webhooks for local dev (`gh event listen`)

`gh` (seen 28 Nov 2026) offers `gh event listen --resource <PR url> --event com.github.pull_request.review.submitted.v1,com.github.pull_request.state.changed.v1`: it waits for the next event on a resource and prints it as one JSON line, with no public endpoint. Event subscriptions are in preview and may not be enabled for every account. If it fits, local `fact dev` could wake waiting runs (reviews, PR state, maybe CI and issue events) and the task mirror on events instead of polling, the same way webhooks do once hosted (#114). To find out before relying on it: which resources and event types exist (issues, labels, sub-issues, comments, check suites), whether it works with a GitHub App installation token or only a user login, whether there is an API behind it rather than the CLI, and what it costs in rate limit. Events carry no details, so fact would still read GitHub after each one.

## Organizations: harness accounts and config (M8.5)

Decided 29 Nov 2026 (`docs/spec/16-decisions.md`, Organization config as code, Harness accounts):
- An organization's pools, harness accounts and defaults as files in its config repository (the project's home when there is one project in one repository), loaded and versioned like `.fact/`; pools leave the factory settings.
- Several accounts with fallback: a session moves to another account's credentials when one hits its limit; evaluate a proxy like [dario](https://github.com/askalf/dario) before designing the pool ourselves. Subscription credentials stay on runners the person owns (`docs/spec/16-decisions.md`, No Claude subscription credentials in the factory), so this applies to API keys and providers.
- The harness account store: API keys and cloud-provider credentials (never a Claude subscription) encrypted in the factory database, set on the organization's Settings page, handed to a runner only for its own active runs; budgets per account; a step names an account or takes the default.

## Usage reserve and Claude credentials (incident, 1 Dec 2026)

Runs were scheduled while the account's five-hour window read about 100% (about 18:15 to 18:40 UTC; two runs, `1b09c8c0` and `0ea3f02c`, started at 18:38 and 18:39 and a person stopped them within a minute). What was found, from the API log, the worker logs and a copy of the database:

- The current runner paused correctly (`free: 0`, `paused_until` set, from the stream's windows). A runner of generation 46, still draining and built before #362, heartbeated as the same machine (`kryopc`) with `free: 2 / 1`, `paused_until: None`, from its own stale in-memory windows (account `claude`, its reads refused with 429). The two heartbeats alternated every 30 s on the one `runner_heartbeats` row of (pool, machine), and each one that reopened the pool woke `start_ready`. Generation 46 ended at 20:32; only generation 50 runs now.
- A heartbeat row is per (pool, machine), so every generation of a machine overwrites the others', slots included (the `docker` pool alternated `free: 1` and `free: 2`). Not checked: whether the pool's cap is exceeded while two generations overlap.
- The runner's token is a `claude setup-token` token: it cannot read the usage endpoint (`account_usage_unreadable`, `can_read=False`), so nothing in the factory reads usage. Windows arrive only when an agent step ends, and use of the same account outside fact (interactive Claude Code sessions) is invisible until then.
- Unexplained: the account `claude` rows hold exactly `five_hour 0.5` and `seven_day 0.25`, rewritten every 5 minutes.

Decided 2 Dec 2026: no patch to the heartbeats. Usage becomes a pause stored per runner pool, written by the runner that holds the credential (`docs/spec/19-cloud.md`, A runner pool can be paused; `docs/spec/16-decisions.md`), and the change is a breaking upgrade on purpose, so no older generation overlaps.

## Runners and slots page (planning, 3 Dec 2026)

A page that shows how many runners and slots there are and the state of each (connected, free, held by which run, paused and why), with the elements that can be paused or resumed from it. Not designed yet: plan it with the person first (issue "Runners and slots page"). It builds on the pool pause (`docs/spec/19-cloud.md`) and shows each pool's pause and who set it. Not in v0: a UI to pause polling.

## Claude subscriptions (decided 2 Dec 2026)

The factory never stores a Claude subscription credential or offers a sign-in with a Claude account (Anthropic's terms, `docs/spec/16-decisions.md`). A subscription runs on a runner the person owns, signed in by them; fact-hosted pools use API keys or a cloud provider through the account store. Open: how a person enrolls and re-authenticates their own runner from the UI without the factory touching the credential.

## Cloud deploy

- The hosted control worker stays on the previous factory version after a deploy (seen on the first deploy, #234, 1 Dec 2026): its log shows the supervisor (`fact control`) starting the old factory SHA, which `GET /api/v1/version` no longer names as current, and never the new one, until the service is restarted by hand (`docs/deploy.md`, step 11). Find why the supervisor misses the version change (it should follow the API's current version, as `fact runner` does) and fix it, so a deploy needs no restart.

## `fact runner` as an OS service

`fact runner` runs in the foreground (M5). Later, for machines you enroll: install it as a Windows service, launchd agent or systemd unit that starts at login and restarts on a crash. Only useful on personal machines; cloud pools spawn their own runners.

## AI edit in Settings

`11-ui-and-notifications.md`, Editing config: Settings' **AI edit** (an agent makes the change and opens a PR, on the interactive step, built with the planner) was left out of M6 (#315). A refused version's **Fix with AI** (`11-ui-and-notifications.md`, Refusals) opens it with a prefilled prompt, so its issue waits on this. Plan it with Settings: which workflow it runs (the factory project's, or the project's own), its light workspace, how the prompt is passed in, and `fact-check` at the factory's version in the session.

## Pools page

A page for the factory's runner pools and their connected runners (`GET /api/v1/pools` has the data: pool type, cap, slots, runners with machine id, last seen, paused until, `PoolLoad.hold`). It becomes the link of a `machine` refusal's card (`11-ui-and-notifications.md`, Refusals), which links nowhere until it exists. Pool tokens (`POST /api/v1/pools/{pool}/tokens`) could be managed there too.

## Public showcase: listing and search

Public projects (`16-decisions.md`, Public projects) are reached by direct link only. Later: an anonymous landing that lists the factory's public projects, and a search over them, built on a `visible(viewer)` query helper every listing goes through, with the leakage walk in `19-cloud.md`, Auth extended to it. Needs a decision on who curates the list (an admin flag per public project, or all of them) and what `/` shows a signed-out visitor.

## Site copy: fact is never an admin on your repository

Say on the landing page and the public docs that fact asks for no administrative right on a repository (`16-decisions.md`, fact is never an admin on a repository), and that the few settings that help (merge method, auto-merge, delete head branches) are advice in Settings, for the person to change. Read `docs/brand/voice.md` first.
