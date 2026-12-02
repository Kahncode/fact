# Backlog

The map of what is not done yet. Work that is specced and tracked is a GitHub issue: this file links it and never repeats it. An item with no issue is here only until someone files it (`fact:idea` if unplanned).

**Organized by horizon, then by theme.** Last checked against `main`: 2026-12-02.

**The three big tickets:** security (open to outsiders), finishing the website, and a cloud runner pool on Daytona. Security and the site gate going public; the pool gates the hosted factory not needing a PC.

| Tag | Meaning |
|---|---|
| `#123` | Open GitHub issue; the issue is the truth |
| `confirmed` | Checked in the code on the date above: still true |
| `unverified` | From the old backlog, not checked: verify, then file or delete |
| `needs you` | Blocked on a person's decision or action |

---

## Now (the next weeks)

### Security: open to outsiders

Goal: a public project can take issues and PRs from strangers, and the public site and API survive bots. Safe today only because the owner alone sets `fact:ready`. Candidate epic (ask before creating: `fact:planned` or `fact:ready`).

| Item | Issue | Priority |
|---|---|---|
| railway-plan runs PR-branch code with the production Railway token | #516 | urgent |
| Pin the issue text a maintainer approved; stop runs when an outsider changed it | #517 | high |
| Shared `/repos` cache volume carries a sandbox's changes into later runs | #519 | high |
| Confine step log and transcript refs to the step's own run | #520 | high |
| Keep gates, instructions, session state out of anonymous run and task reads | #521 | medium |
| Planning sandbox can reach the default branch and the worker: record or close | #522 | medium |
| Trust fact comment markers only when written by the App | #523 | medium |
| Stop exposing signed-in people's email to anonymous viewers | #524 | medium |
| repository-setup admin only; cap anonymous reads that reach GitHub | #525 | medium |
| Check a project's listed repositories are ones its maintainers may write | #526 | low |
| Rendered markdown: no remote images, add a CSP | #527 | low |
| Classify input: cheap triage, prompt-injection hardening (spike) | #273 | |
| A public project's page names its pool's hidden projects | #456 | |
| Protect `main` with a ruleset requiring `ci-ok` | #470 | needs you |
| Auto-merge of sensitive paths: classify globs relaxed until 1.0 (`.fact/workflows/standard.py`); restore for `worker/`, `sdk/`, `core/`, `.fact/workflows/`, `.claude/hooks/`, `.github/` and the classify rule | confirmed, no issue | at 1.0 |
| Never add an issue template that applies `fact:ready`; approve outsiders' workflow runs; no `pull_request_target` | standing rule | |

#### Trusted inputs only (design, to spec as an epic)

Principle: shrink the prompt-injection surface to people with write rights. Nothing an outsider wrote reaches an agent.

- Everything an agent reads from people (issue body and edits, comments, review comments, gate and question answers) comes only from users with `write`, `maintain` or `admin`. Anyone else's text is not filtered inside the prompt, it is never passed at all. Review waits already ignore outsiders' reviews and comments (`fact.worker.reviews.Maintainers`, `fact.worker.outsiders`); extend the same rule to every input path, the issue body and `Depends on` lines first (#517)
- The agent cannot read GitHub: no issues, no PRs, no comments. Spec 09 says the docker pool gives a session a read token: remove it (or scope it to git clone of the run's repositories only), and hand the agent what it needs through the prompt, which fact assembles from trusted sources. Check what `gh` and the token allow today before specifying
- Revisit #496 (maintainers' comments in the agent's context) under this rule: only trusted authors, assembled by fact, never fetched by the agent
- #273 (classify input hardening) becomes the second layer, not the first

#### Secret redaction (first in the next security batch)

A basic scrubber exists (`core/src/fact/core/scrub.py`): on read, for the logs and transcripts anonymous visitors get, exact values of the API's own secrets plus vendor-prefixed patterns. Harden it, surface by surface, and file each as an issue: artifacts and diffs, comments and PR text fact posts (scrub before posting: a GitHub comment cannot be scrubbed later), notification text, run outputs, what a signed-in viewer without write rights sees. Check the run's own tokens (per-run GitHub token, harness credential in the sandbox) are in the exact-value list, since an agent can print them. Details in `docs/research/2026-12-software-factory-feature-gaps.md`, item 8.

#### Edge protection (Cloudflare) and release gate

- Rate-limit anonymous traffic and detect bots and crawlers at the edge: Cloudflare rate limiting rules, bot management (Bot Fight Mode or Super Bot Fight Mode, per plan), WAF managed rules, Turnstile on the signup form, caching for anonymous reads of public projects. Best practices to research, then spec. Pair it with an app-level limit on anonymous reads that reach GitHub (#525)
- Before the public release, run the Cloudflare security skills over the site and the deployment (Access, WAF, Turnstile, Workers best practices) and fix what they find. Make it a checklist item of the go-live issue #423
- Order: #516 first (production token), then secret redaction and trusted inputs, then the anonymous read fixes (#520, #521, #524, #525), then edge protection, then the release scan

### Follow-ups and agent context (just shipped, loose ends)

| Item | Issue |
|---|---|
| A run with no changes skips every change step and still files follow-ups | #539 (running) |
| Applying a proposal drops labels fact does not define | #531 (running) |
| Follow-ups cap: constant or setting | #532 needs you, #537 duplicate: close one |
| Standard's follow-ups send `task_filed` | #534 |
| Filed filter in the inbox | #535 |
| `$task_labels` in the other agent prompts | #528 |
| Set the workspace up before merging the base | #546 |

### Insights and Runs UI (in flight)

#540 Runs filters for Insights links (running) · #541 Insights sidebar · #542 compact numbers · #543 rename merge buckets · #544 links from tiles and charts · #545 Inbox filters in sidebar · #536 Insights sidebar on narrow screens (decide).

### Reliability and bugs

| Item | Issue |
|---|---|
| Duplicate comments after a retry or resume: tag each with a hidden `<!-- fact:run:<id>:<event> -->` marker (no marker exists in code) | confirmed, no issue |
| `report_status` loses the event on a 403 secondary rate limit: `permanent()` treats every 4xx but 429 as final (`worker/activities/task_status.py:39`) | confirmed, no issue |
| Foreign push during a review wait ends the run only when fact acts on a review (`ChangeSetFlow.own_head`): report it as the wait's own event | confirmed, no issue |
| Tests must not download Temporal's test server at run time | #490 |
| Windows: pytest-timeout `os._exit`s and leaves Temporal test servers and pytest children running; fix with a Job Object or a conftest guard | unverified |
| `worker/tests/test_agent_step.py` is 541 lines (limit 300): split | confirmed, no issue |
| `write_context` is defined (`core/tasks/base.py:177`) and called by nothing: decide or delete | confirmed, no issue |
| `type:incident` is aliased to `bug` (`github_fields.py:16`): own type only if incidents need their own workflow | confirmed, decide |
| Detect and recover runs no worker serves | #374 |

### Runners and operations

Runners and slots page with pause and resume #444 · notification when a project's queue is starved #507 · sandbox images built by CI, pulled from a registry #355 (epic) · QueueMerge via GitHub's merge queue #128.

### Site and launch (big ticket)

Finish and ship sofact.dev: copy and illustrations are waiting on you, go-live waits on the security release gate above.

Landing page v1 #413 (epic) · rewrites itself per minor release #422 · go live: Cloudflare Pages, Resend, Discord, privacy #423 · plan final copy #426 needs you · illustrations in Gemini #425 needs you · app illustrations #409 · "fact is never an admin" copy #473 · generated logos #72.

---

## Next (milestones)

Order between 1 and 2 is open: harnesses are mostly adapter work, the pool is a bigger spec. Both come after security and the site.

### 1. Harnesses: OpenCode / Pi with OpenRouter or any API key

Today only Claude Code runs (`ClaudeCodeHarness`, arguments fixed in the adapter). The selection layer already exists: harness and model resolve per stage from the step override, the workflow's `stages`, then the project's `defaults` (`fact.worker.routing.choose`), so a second harness is mostly an adapter plus credentials. Specced in `09-runners-and-harnesses.md`; nothing filed yet.

- Adapter for OpenCode and for Pi (subprocess, same contract: transcript lines, structured answer, usage, session resume)
- Provider credentials: OpenRouter and other API-key providers. Per-project harness accounts, stored by fact and chosen in project config (decided 1 Dec 2026), handed to a runner only for its own active runs, never a Claude subscription. This is the first slice of M8.5's account store
- Required-inputs check per harness (CLI present, credential present): refuse the version at load, fail a step as a factory error and notify (planned, 28 Nov)
- Per-step harness arguments (`step_defaults`, planned)
- Cost: usage stays what the harness reported; OpenRouter reports cost, others may not (NULL, never estimated)
- Compare models per stage with the existing step-level harness/model records; the benchmark side is v0.2

### 2. A cloud runner pool on Daytona (big ticket)

A `daytona`-type pool (Daytona first; evaluate E2B, Modal, Fly Machines only if it falls short) beside `local`, `docker` and `github`: sandboxes on demand instead of a PC. Needs a pool type behind the `Runner` interface (prepare, exec, teardown), image delivery without a local Docker build (links to #355, sandbox images from a registry), and a cost model (compute next to inference in cost per PR). Evaluate first, then spec; nothing filed.

### 3. Agent quality and planning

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
- Docker build cache from sandbox builds is not pruned by `fact cleanup`: use a fact-only `buildx` builder, prune in `cleanup`, remove in `reset` (no match in cleanup code: likely open)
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

- **Charts follow what a run produced, not PR merges.** Not every workflow makes a change set (`report` does not). The run-end bars (`merged_by_fact`, `merged_after_review`), `merged_days` and the autonomy shares (`auto_merged_share`, `needed_person_share`) are built on merged change sets and mislead for such a workflow; build them from the run's outputs (`RunOutput`: change set, tasks, nothing) and show a chart only where a workflow's outputs make it meaningful (`api/insight_schemas.py`). First item of the phase
- **Headline cost per PR:** a global figure, the median, split by size. Today only `cost_per_task_usd` exists (total cost over tasks done, not tied to PRs)
- **Cost per stage over time:** a per-day cost series beside the run-time one (`StageDay` has run time only; the project has a per-day cost series, a stage does not)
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
| **M8.5** | Organization config: pools, accounts, defaults as files in an org config repo; the account store grown from the harness milestone to cloud credentials; budgets per account (`16-decisions.md`). Includes several Claude accounts with fallback (evaluate a proxy such as dario) and how a person enrolls their own runner without the factory touching the credential |
| **M10** | Billing for third-party users and for clients' projects run inside sofact |
| **M11** | `@fact` comment trigger; multi-repo change sets |
| **M12** | Hardening: budgets that pause runs |
| **Codex harness** | After the OpenCode / Pi milestone proves the adapter contract; its own milestone |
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

- Handoff note on `failed` and `needs_human` ends: **still open.** The note is written only by the stop path (`sdk/stop.py`) and its text says "was stopped". Candidate issue under Reliability.
- `fact workspaces prune`: **not needed.** `fact cleanup` already removes ended runs' workspaces, containers and volumes. Dropped.
- Hosted control worker following the API's version: **done.** Dropped.
