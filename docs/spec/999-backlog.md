# Backlog

What survived from the old `tasks/backlog.md`. Done work lives in the code and the spec; anything tracked by a GitHub issue was dropped. Items under **Verify** may already be done: check the code, then delete or file them.

## Untrusted input (public repos)

Safe today because only the owner sets `fact:ready`. Close these before outsiders can reach a project:

- **Issue edits after ready.** `GitHubIssuesSource` reads the body (and `Depends on #n`) at every sync and start, so an outsider's `fact:ready` issue can be rewritten into a prompt injection. Start only issues by a trusted author (`author_association` `OWNER`/`MEMBER`/`COLLABORATOR`, or a permission check) and freeze the body at first start (hash or `updated_at`); an edit by someone without triage access holds it with `fact:needs-human`. (#273 is related: classify input.)
- **Auto-merge of sensitive paths.** `.fact/workflows/standard.py` relaxes the classify globs until 1.0. Restore the globs forcing `human_review` for `worker/`, `sdk/`, `core/`, `.fact/workflows/`, `.claude/hooks/`, `.github/`, and the classify rule in `.fact/prompts/classify.md`, at 1.0.
- Never add an issue template whose `labels:` applies `fact:ready`. Require approval for outside contributors' workflow runs; keep CI off `pull_request_target`.

## Bugs and gaps

- **Duplicate comments.** A retried `report_status` or resumed run can post the same comment twice (PR links after a restart). Tag each with a hidden `<!-- fact:run:<id>:<event> -->` marker and skip when the issue already has it.
- **`report_status` and 403.** Every 4xx but 429 is treated as permanent, so a 403 secondary rate limit loses the event. Detect it (`retry-after`, `x-ratelimit-remaining: 0`) and retry.
- **`write_context`** is called by nothing: decide what context the factory writes into the issue body, and whether the reader strips it from `Task.body` and the acceptance criteria.
- **`type:incident`** is aliased to `bug` (`core/tasks/github_fields.py`). Add the task type if incidents need their own workflow.
- **`worker/tests/test_agent_step.py` is 541 lines** (limit 300): split it.
- **Orphaned test processes on Windows.** pytest-timeout uses its `thread` method (no SIGALRM): it `os._exit`s, so the Temporal test servers and pytest's python child survive. Fix with a Job Object (`KILL_ON_JOB_CLOSE`) or a conftest guard that kills the servers at exit. Keep `timeout_method` unset (Linux/macOS use `signal`, which is fine).
- **Foreign pushes during a review wait.** A PR head none of the run's pushes left ends the run `needs_human` only when fact acts on a review (`ChangeSetFlow.own_head`). Report it as the wait's own event so the run ends at once.

## Verify (may be done)

- Handoff note on `failed` and `needs_human` ends, not only `stopped` (`worker/handoff.py`).
- `fact workspaces prune` for workspaces of runs that never opened a PR; maybe `fact cleanup` covers it.
- Docker build cache from sandbox builds is not pruned by `fact cleanup`: use a fact-only `buildx` builder (`worker/sandboxes.py`), prune it in `cleanup`, remove it in `reset`.
- Agent or shell processes outliving a hard-killed worker can start a second `claude --resume` in the same worktree. `cli/job_object.py` exists; does the worker use it?
- Workspace recovery and `refs/fact/<run>/wip` pushes (distributed runs); several named workspaces in one run.
- Hosted control worker staying on the old version after a deploy (`fact control` should follow the API's version; check `docs/deploy.md` step 11 is gone).

## Ideas

- **Suspend a project:** hide it and load or schedule nothing, keeping runs, costs and history; resume later. (Delete is a hard delete today.)
- **Experimental-use waiver at sign-in:** "I understand that this is experimental, that this can create irreparable damages, and that sofact.dev or the maintainers of the fact project cannot be held liable for any damages resulting from the use of this." Needs: where it shows, how acceptance is recorded per account, re-acceptance when the text changes, a legal read.
- **Notifications:** address them to a person (starter or assignee); per-user preferences, reminders, quiet hours, Slack and Discord.
- **Evaluate Temporal's Claude Agent SDK plugin** against the subprocess harness.
- **`gh event listen`:** event subscriptions without webhooks, to wake runs and the mirror in local dev. Unknowns: which resources and events, App token or user login only, an API behind it, rate cost.
- **`fact runner` as an OS service** (Windows service, launchd, systemd) for enrolled personal machines.
- **Public showcase listing and search:** an anonymous landing listing public projects, a `visible(viewer)` helper every listing goes through; who curates the list, what `/` shows signed out.
- **Claude subscriptions:** how a person enrolls and re-authenticates their own runner from the UI without the factory touching the credential.
- **Several Claude accounts with fallback** (evaluate a proxy like dario) and the harness account store: see M8.5.
- **Run queue:** a limit on waiting runs, so open PRs and gates do not outgrow reviewers.
- **Planner follow-ups:** talking a gate through, onboarding's `configure` on the interactive step, the MCP server, unattended planning, a ruleset for the direct push, the spec out of the repository.
- **Workflow routing:** parked until projects run several workflows with different outputs (`17-future-ideas.md`).

## Insights ideas

- Autonomy: share of merged PRs with no human code push; autonomy ratio avg/p50/p90.
- PR cycle time, median per stage (kickoff to PR, first review, merge).
- Cost per PR: median, by size (S/M/L/XL at 100/500/1,000 changed lines), most expensive PRs, by cost source.
- Opened vs merged PRs over time; runs by workflow, status, trigger and model; spend by who triggered; tokens and cost per model per day.
- Tool, skill, MCP and hook usage per session; user turns per session; files by language; commits and PRs per day.
- Scorer cards (LLM judge per run) and benchmark suites replaying past tasks against new factory versions.
- Self-improvement: follow-up runs that open PRs on fact's own workflows and prompts, listing the regressions they address.
- Usage windows over time, alerts at 80% and 100%; insights per organization.
- Release ticks on workflow duration charts (a release or a `.fact/` commit, named on hover); revisit splitting stats by minor release once releases slow down.
- Split a workflow's insights by experiment variant (`runs.experiments`).

## Later milestones

- **M8.5** Harness accounts and organization config: pools, accounts and defaults as files in an organization config repository; the account store (API keys and cloud credentials, never a Claude subscription) encrypted in the database, handed to a runner only for its own active runs, with budgets per account (`16-decisions.md`).
- **M10** Billing for third-party users, and for clients' projects run inside sofact.
- **M11** `@fact` comment trigger, multi-repo change sets.
- **M12** Hardening: Codex harness, budgets that pause runs.
- **Linear task source:** in the spec, not scheduled.
- **v0.1** a second runner pool. **v0.2** scoring and benchmarks: LLM-judge scorers on every run, and past issues replayed against a new fact version (prompts, workflows, models).

## Tracked in GitHub issues (not repeated here)

Runners and slots page and Pools page #444; Fix with AI and AI edit #366; site copy #473; landing page, site and domain #413, #422, #392; run recovery #374; sandbox registry #355; merge queue #128; generated logos #72.
