# Backlog

The map of what is not done yet. Work that is specced and tracked is a GitHub issue: this file links it and never repeats it. An item with no issue is here only until someone files it (`fact:idea` if unplanned).

**Organized by horizon, then by theme.** Last checked against `main` and the tracker: 2026-12-08. Done work is not listed. Filed work is linked by its open issue (planned, ready or running), so an item without a number is not filed yet.

**The road to 1.0 (below) is the gate.** Inside it, the big tickets are operating the hosted factory (environments, backups, alerts) and committing the SDK and API; security and the site gate going public. The Daytona pool comes after 1.0: compute is the user's own at first.

| Tag | Meaning |
|---|---|
| `#123` | Open GitHub issue; the issue is the truth |
| `confirmed` | Checked in the code on the date above: still true |
| `unverified` | From the old backlog, not checked: verify, then file or delete |
| `needs you` | Blocked on a person's decision or action |

---

## Road to 1.0

**1.0 is** (decided 4 Dec 2026, `16-decisions.md`, What 1.0 is): cloud hosted; fact built by the production factory, not a local one; reasonable security; fact public, read only; the SDK, abstractions and API reviewed and committed, so breaking changes are rare. Compute and keys are the user's own: fact holds no third-party credential (`16-decisions.md`, Secrets come from the runner pool).

**Not in 1.0:** spend limits (bring your own key and compute), the Daytona pool, outsiders' issues (1.0 runs maintainers' issues only), organizations beyond rows (project names stay one namespace, so they change no URL).

Items below link the sections further down rather than repeat them. The road is spec for now: its items get filed only when planned.

### Operate the hosted factory

| Item | Issue |
|---|---|
| Three environments: development, staging, production; every version bump to staging, which runs a canary project; production on a release a person cuts by tag (`16-decisions.md`, Three environments) | no issue |
| **Backup and recovery** (first): factory database (Supabase point-in-time recovery), Temporal's database, the artifact store; recovery targets written down; a restore tried on staging, then on a schedule | no issue |
| Alerting: errors and health of `api`, `control-worker`, `sync`, `temporal` and the runners reach a person without the UI open | no issue |
| Observability of the app: errors and traces from the UI (uncaught errors, failed API calls) and from `api`, `control-worker`, `sync` and the runners, grouped and searchable in one place, each carrying its `run_id` and request id; the source alerting reads. Tool to choose (PostHog's error tracking, Sentry, or OpenTelemetry to a hosted backend) | no issue |
| Product analytics in the app (PostHog): which pages and actions people use, where they stop (onboarding, planning, the Inbox), with no task or code text captured, IP capture off, EU or self-hosted; the app's privacy notice says what is collected. The site stays without analytics unless decided (its privacy page promises none) | no issue, needs you |
| Admin dashboard with a kill switch: start nothing factory-wide, stop every run, pause a pool or project; reachable through the API when the UI is down (outside dev there is no switch today) | no issue |
| Retention: decide how long logs, transcripts and artifacts are kept (kept forever today, `10-observability.md`) | no issue |
| Migrations go expand and contract, so a release can be rolled back and nothing stops every run (`19-cloud.md`, Upgrades 7); revisit the draining cap (Upgrades 5) | no issue |

### fact builds itself on production

How we work with fact rather than a feature, in 1.0 all the same (`16-decisions.md`, fact builds itself on production).

| Item | Issue |
|---|---|
| A project runs on its newest compatible config: the worker keeps the newest `.fact/` whose `fact` range includes it, the scheduler keeps starting its tasks, a notice instead of an error | no issue |
| fact's CI checks `.fact/` against the production release's SDK: passes there, or its range excludes that release | no issue |
| Move fact's project to production on its own pool (#651); retire the local pinned factory for fact's tasks | #651 |
| Break-glass runbook (roll back a release, restore, fix by hand), tried once on staging | no issue |
| Route issues between factories with `fact:factory-<name>` (no label: production), so work needing unreleased fact or risking the factory runs on staging or a local factory (`16-decisions.md`, Routing a project's work between factories) | no issue |
| `merge_all` becomes `merge`, so sensitive paths wait for a person | see Security |

### Reasonable security

**Model screening of untrusted content (#273) is a major blocker: 1.0 does not ship without it.** Every piece of untrusted content that reaches an agent (comments, review text, CI logs, fetched pages, dependency files) is screened by a model, measured on fact's own inputs (layer 4, `14-dogfooding-and-safety.md`, Security strategy).

Besides it, Security: open to outsiders (below), narrowed for 1.0 to what a hosted, publicly readable factory running maintainers' issues needs: edge protection and the Cloudflare pass (go-live #423), the egress allowlist, dependency and secret scanning on fact's repository, a commit fact did not push ending the run (#794), and the trust rule revisited at 1.0. The checklist of these is the bar. Done: secret redaction (#699–#703) and anonymous reads that never reach GitHub (#525).

**Project isolation is a blocker for external users** (`16-decisions.md`, Project isolation): no project's code in a factory process (its workflows and control activities on its own runners), a Temporal namespace per project, run-scoped GitHub tokens for confirmed repositories only, pools in project config, and the inference proxy for the factory's own sessions (onboarding) before onboarding anyone else's project. Its epic is #749 (planned), with #651, #750, #751, #752 and #753 ready; the run-token and repository-admission bugs #672 and #673 belong to it. The proxy is not designed yet.

### fact public, read only

fact's own project public on production (public projects exist); what an anonymous viewer reads is scrubbed (secret redaction) and rate-limited (edge protection).

### Committed SDK, abstractions and API

| Item | Issue |
|---|---|
| Review and list what is committed at 1.0 (`fact.sdk`, the step and harness protocols, the `.fact/project.yaml` and schedule schemas, prompt variables, the runner API) and what stays internal (routes only the UI calls) | no issue |
| Deprecation policy for the committed surfaces; semver from 1.0 | no issue |
| Tagged releases; a project's CI checks against a release, not fact `main` (`.github/actions/check`, the `uvx` command) | no issue |

### Bring your own compute and key

Runner enrollment in the UI: create a pool token, copy one command, see the runner connect (#444) · pools owned by an organization or project (#651) · sign-ups.

### Quality and visibility

| Item | Issue |
|---|---|
| Code quality monitoring, analysis and dashboards (Peter's dashboards): tare, the codebase metrics collector, its public dashboard and Action, and its move to its own repository | #777, #778, #779, #780, #784, #781 (needs you) |
| Docs website: SDK reference, `.fact/` authoring, runner setup | no issue |

### Reliability

The open items of Reliability and bugs (below): `report_status` duplicate comments and the 403 rate limit (#793), a foreign push ending the run wherever it is (#794), a handoff note at every run end (#795), runs no worker serves (#374), and orphan control (Runners and recovery).

---

## Now (the next weeks)

### Security: open to outsiders

Goal: a public project can take issues and PRs from strangers, and the public site and API survive bots. The strategy is decided (`14-dogfooding-and-safety.md`, Security strategy: trusted text only, a sandbox that reaches little, the default branch only through PRs fact checks on GitHub, untrusted content screened); its first tasks are filed `fact:ready`. What is left:

| Item | Issue | Priority |
|---|---|---|
| Screen untrusted content with a model (Jev first, then Haiku), measured on fact's own inputs: layer 4 after the easy guards | #273 | 1.0 blocker |
| Egress allowlist: a proxy with a default list each project extends in `.fact/project.yaml`; also refuses host and LAN addresses | no issue | |
| Open source projects: a maintainer approves an outsider's issue text (the text pinned when marked ready, held again on an outsider's edit) instead of runs taking maintainers' issues only | no issue | |
| At 1.0: `merge_all` becomes `merge` in `.fact/workflows/standard.py`, so the sensitive paths in its classify rules wait for a person | no issue | at 1.0 |
| Never add an issue template that applies `fact:ready`; approve outsiders' workflow runs; no `pull_request_target` | standing rule | |

Revisit #496 (maintainers' comments in the agent's context) under the trust rule: trusted authors only, assembled by fact, never fetched by the agent.

#### Secret redaction follow-ups

Secret redaction is built (#699–#703). Left: betterleaks installed ahead, never downloaded at runtime: in the sandbox image #725, then required #726, its tools volumes removed by cleanup #733 · a merge commit's conflict resolution checked before a push #734 · a push checked with the read token the runner holds #735 · a warning when a post with no step of its own scrubbed a secret #729 · a streamed reply split across polls #786 (running).

#### Edge protection (Cloudflare) and release gate

- Rate-limit anonymous traffic and detect bots and crawlers at the edge: Cloudflare rate limiting rules, bot management (Bot Fight Mode or Super Bot Fight Mode, per plan), WAF managed rules, Turnstile on the signup form, caching for anonymous reads of public projects. Best practices to research, then spec. Anonymous reads already never call GitHub (#525)
- Before the public release, run the Cloudflare security skills over the site and the deployment (Access, WAF, Turnstile, Workers best practices) and fix what they find. Make it a checklist item of the go-live issue #423

### Follow-ups and agent context

| Item | Issue |
|---|---|
| Filed filter in the inbox | #535 |
| `$task_labels` in the other agent prompts | #528 |

### Insights and Runs UI

Insights sidebar on narrow screens (decide) #536 · people shown with their GitHub avatar #652.

### Reliability and bugs

| Item | Issue |
|---|---|
| Task-event comments carry a hidden marker so a retry posts nothing twice, and the 403 secondary rate limit is retried instead of dropping the event | #793 |
| A commit fact did not push on the task branch ends the run `needs_human` wherever it is (a gate, the CI and review waits), not only when fact next pushes or acts on a review | #794 |
| A handoff note at every run end, not only a stop | #795 |
| Remove the unused factory context section (`write_context`), dead since the initial spec | #798 |
| Detect and recover runs no worker serves | #374 |
| Correctness bugs filed as planned: `merge_all` lost after a base sync #663 · a refused `Agent(paths=...)` step resets another step's uncommitted work #619 · required checks that have not reported yet #677 · a forced stop of a planning run holds its task #694 · sandbox files read without the agent's `sh` #664 | #663, #619, #677, #694, #664 |
| Windows: pytest-timeout `os._exit`s and leaves Temporal test servers and pytest children running; fix with a Job Object or a conftest guard | unverified |
| `worker/tests/test_agent_step.py` is 303 lines (limit 300): split | confirmed, no issue |
| `type:incident` is aliased to `bug` (`github_fields.py:16`): own type only if incidents need their own workflow | confirmed, decide |

### Runners and operations

A pool belongs to one organization or project, never shared; the factory has its own (#651, ready) · runners and slots page with pause and resume #444 · notification when a project's queue is starved #507 · sandbox images built by CI, pulled from a registry #355 (epic) · QueueMerge via GitHub's merge queue #128.

### Site and launch (big ticket)

Finish and ship sofact.dev (epic #413): the final copy and the illustrations are done (#426, #425); go-live waits on the security release gate above.

Go live: Cloudflare Pages, Resend, Discord, privacy #423 needs you · rewrites itself per minor release #422 · "fact is never an admin" copy #473 · generated logos #72.

---

## Next (milestones)

The harness protocol is built (#706: Claude Code, Codex and Pi as `fact-harness`); its follow-ups are below. The Daytona pool comes after 1.0.

### Harness follow-ups

Usage windows for subscriptions other than Claude's, in the runner #713 · fact's own `Standard` running some steps on Pi #712 · a harness `credential_error` as a factory error #717 · a harness's CLI checked before taking its version #738 · each harness's required inputs checked #743 · Codex: a session resumed from another workspace #744, its sandboxes inside the docker sandbox #745, usage on a resume #746.

### 1. A cloud runner pool on Daytona (after 1.0)

A `daytona`-type pool (Daytona first; evaluate E2B, Modal, Fly Machines only if it falls short) beside `local`, `docker` and `github`: sandboxes on demand instead of a PC. Needs a pool type behind the `Runner` interface (prepare, exec, teardown), image delivery without a local Docker build (links to #355, sandbox images from a registry), and a cost model (compute next to inference in cost per PR). Evaluate first, then spec; nothing filed.

### 2. Agent quality and planning

- Maintainers' issue comments in the agent's context #496
- Meta prompts the factory injects into every agent step #497
- Keep the project template in step with fact's own prompts #499
- Incremental review and merge #486
- Planner follow-ups: talk a gate through, onboarding's `configure` on the interactive step, the MCP server, unattended planning, a ruleset for the direct push, the spec out of the repository
- Run queue limit, so open PRs and gates do not outgrow reviewers
- From the feature research (`docs/research/2026-12-software-factory-feature-gaps.md`; numbers are its items):
  - 1 Event-triggered automations (a GitHub event starts a workflow) with stock templates (dependency bumps, flaky tests, stale PRs, CI auto-fix on `main`); needs the trusted-inputs rule. Long term, same item: an inbound webhook that answers a gate, with a signed per-gate credential, the caller in the audit log, and an outbound webhook when a gate opens
  - 2 A `verify` tool the implementing agent calls inside its session, with trimmed output; try it as an experiment on `standard`
  - 3 Curated tool and MCP lists per step (with the security epic)
  - 4 Warm sandboxes, snapshots and start latency: questions for the Daytona pool spec
  - 6 Review of PRs fact did not write, and fixing its own findings before posting
  - 7 Start work from Slack

### Runners and recovery

- `fact runner` as an OS service (Windows service, launchd, systemd) for personal machines
- Orphan control: agent or shell processes outliving a hard-killed worker can start a second `claude --resume` in one worktree. `cli/job_object.py` is used by `web_dev.py` only, not the worker: confirmed open
- Docker build cache from sandbox builds is not pruned by `fact cleanup`: use a fact-only `buildx` builder, prune in `cleanup`, remove in `reset` (confirmed open: `cli/sandbox_cleanup.py` leaves Docker's build cache, which carries no label)
- Workspace recovery and `refs/fact/<run>/wip` pushes for distributed runs (no match in code: open); several named workspaces in one run
- `gh event listen` to wake runs and the mirror in local dev without webhooks: unknowns are resources, token type, API behind it, rate cost

### Product

- Visual proof of the work: screenshots of affected screens and previews attached to the PR (research item 5; dogfood on `web/` first)
- Fleet-wide changes: one parent task fans out one run per repository, with a results table (research item 9)
- Event sources beyond GitHub, such as Sentry errors becoming idea tasks from a trusted source (research item 10; ties to `type:incident`)
- Playbook from a good run: an agent drafts a `.fact/` PR from a run's transcript, a person reviews it; the small first step of self-improvement (research item 11)
- Health view per scheduled task: success rate, last runs, automatic pause with a reason (research item 12)
- Suspend a project: hide it, load and schedule nothing, keep history (delete is a hard delete today)
- Experimental-use waiver at sign-in: where it shows, per-account acceptance, re-acceptance on change, a legal read
- Notifications addressed to a person (starter or assignee); preferences, reminders, quiet hours, Slack, Discord
- Public showcase listing and search: a `visible(viewer)` helper, who curates, what `/` shows signed out

### Insights, phase 2

Agent-side metrics (tools, turns, sessions; and an expected CI time per project) are gathered in #782 (idea).

- **Charts follow what a run produced, not PR merges.** Not every workflow makes a change set (`report` does not). The run-end bars (`auto_merged`, `human_review`), `merged_days` and the autonomy shares (`auto_merged_share`, `needed_person_share`) are built on merged change sets and mislead for such a workflow; build them from the run's outputs (`RunOutput`: change set, tasks, nothing) and show a chart only where a workflow's outputs make it meaningful (`api/insight_schemas.py`). First item of the phase
- **Headline cost per PR:** a global figure, the median, split by size. Today only `cost_per_task_usd` exists (total cost over tasks done, not tied to PRs)
- Autonomy: share of merged PRs with no human code push; ratio avg, p50, p90
- PR cycle time per stage (kickoff to PR, first review, merge)
- Cost per PR: median, by size (S/M/L/XL at 100/500/1,000 changed lines), most expensive, by cost source
- Opened vs merged over time; runs by workflow, status, trigger, model; spend by who triggered; tokens and cost per model per day
- Tool, skill, MCP and hook usage per session; user turns; files by language; commits and PRs per day
- Release ticks on duration charts; split by experiment variant (`runs.experiments`); usage windows and alerts at 80% and 100%; insights per organization

---

## Later (long term)

| Milestone | What |
|---|---|
| **M8.5** | Organization config: pools and defaults as files in an org config repo (secrets stay the pools'; fact stores none, decided 3 Dec 2026); budgets (`16-decisions.md`). Includes several Claude accounts with fallback (evaluate a proxy such as dario) and how a person enrolls their own runner without the factory touching the credential |
| **M10** | Billing for third-party users and for clients' projects run inside sofact |
| **M11** | `@fact` comment trigger; multi-repo change sets |
| **M12** | Hardening: budgets that pause runs |
| **v0.2** | Scoring and benchmarks: LLM-judge scorers on every run; past issues replayed against a new fact version. Self-improvement runs that open PRs on fact's own workflows and prompts |
| Linear task source | In the spec, not scheduled |
| Workflow routing | Works today, small (below). A real design waits until projects run several workflows whose outputs differ (`17-future-ideas.md`) |
| Holdout checks and simulated dependencies | Checks the implementing agent cannot read; behavioural clones of third-party services (research item 13) |
| Temporal's Claude Agent SDK plugin | Evaluate against the subprocess harness |

---

## Workflow routing today (not a priority)

Which workflow a task runs is picked once, when the run starts (`fact.core.workflow_config`):

1. Each `.fact/workflows/<name>.yaml` declares `serves: {types, complexities}`. The file that matches the task most closely wins: type and complexity 3 points, type alone 2, complexity alone 1.
2. A task no file serves gets the project's `workflows.default`.
3. Planning (`workflows.plan`) and scheduled tasks name their workflow directly and never route.

fact's own project has `standard` (serves every type and complexity), `plan` and `report`, so in practice everything runs `standard`. Routing becomes relevant once harnesses differ: a `complex` task could run a workflow whose `implement` uses a stronger model or a different harness, with no new mechanism. Open design questions (when it matters): match on labels or tracker fields, one ordered rule list vs per-file `serves`, and showing a person which workflow a task will get.

---

## Resolved from the old "Verify" list

- Handoff note on `failed` and `needs_human` ends: **filed** as a note at every run end, #795.
- `fact workspaces prune`: **not needed.** `fact cleanup` already removes ended runs' workspaces, containers and volumes. Dropped.
- Hosted control worker following the API's version: **done.** Dropped.
