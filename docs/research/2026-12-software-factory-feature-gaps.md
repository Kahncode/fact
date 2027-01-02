# Software factory features fact may be missing (research, 2 Dec 2026)

Built on `2026-11-software-factory-ux.md` (Warp Factories and Factory, UX and dashboards; the screenshots in
`warp-factories/`) and `docs/brand/research/competitors-2026-12.md` (their marketing). Those two are not repeated here.
This one looks wider: in-house background agents (Stripe, Ramp, Spotify), product agents (Cursor, Devin, GitHub Copilot)
and the "dark factory" writing (StrongDM), and asks what fact does not have.

**How reliable this is.** Web search only, no account, no page opened in full. Most figures come from write-ups of
company blogs, and the sources disagree with each other (PR counts and adoption shares differ); none is used below as a
number to rely on. The statements about fact come from `AGENTS.md`, `docs/spec/999-backlog.md` and the code I read
earlier, not from a new audit. Searches for OpenHands, Codegen, Sweep and Linear's agents returned nothing usable, so
they are not covered.

## What fact already has (so it is not listed as missing)

Workflows as code with typed steps; planning loop that turns ideas into specs and issues; follow-ups filed as planned or
idea issues; auto-merge by classification and human review otherwise; durable runs on Temporal; scheduled tasks (cron);
interactive planning session; steer, stop and add instruction; gates and agent questions answered on the issue; Inbox
and desktop notifications; per-step transcripts, cost and tokens (NULL when unknown); Insights; experiments; sandboxes
per workflow; runner pools (`local`, `docker`, `github`); public read-only projects; audit log. Planned: scorers,
benchmarks and self-improvement (v0.2), harnesses beyond Claude Code, a cloud pool.

## Gaps, most relevant first

Relevance is against the three big tickets (security, the site, the Daytona pool) and fact's own bets (open source, one
person, workflows as code, risk said out loud).

### 1. Event-triggered automations, with a library of ready ones

- **Who:** Cursor Automations (schedule, GitHub, GitLab, Slack, webhooks, Linear), Warp (GitHub event triggers;
  suggested ones: stale PR follow-up, flaky tests, dependency audit, vulnerabilities, reviewer assignment, CI auto-fix),
  Devin (recurring and one-time scheduled sessions).
- **fact today:** cron-scheduled tasks only. GitHub webhooks wake runs that already exist; they never start one.
- **Gap:** a trigger on a GitHub event (PR opened, CI failed on `main`, label added, release published) that starts a
  workflow, plus stock templates a project can switch on from `scaffold`: dependency bumps, flaky-test triage, stale-PR
  nudges, CI auto-fix on `main`.
- **Fit:** high. It reuses scheduled tasks and the webhook path. Risk: events from outsiders are untrusted input, so it
  depends on the trusted-inputs rule in the backlog's security section.
- **Long term, added 2 Dec: an inbound webhook that answers a gate.** An external service (a deploy approval tool, a QA
  system, a chat bot, another factory) calls a fact endpoint to approve or reject a gate, or to answer an agent's
  question, instead of a person in the Inbox or on the issue. Today only the Inbox (`POST /runs/{id}/gates/{gate_id}`)
  and a maintainer's comment answer one. Needs: a per-gate or per-project signed credential (never a user's cookie), the
  answer recorded in the audit log with the caller as its actor, the same trusted-input rule (the caller is a
  configured, named service, not anyone who finds the URL), and an outbound twin (a webhook fired when a gate opens) so
  the other service knows to answer. Fits the `webhook` auth class that already verifies GitHub's signature.

### 2. A verify tool inside the session, and checks before CI

- **Who:** Spotify (the agent's main tool is a `verify` tool running formatters, linters and tests, hiding the noise
  from its context; an LLM judge compares the diff with the original prompt after the deterministic checks), Stripe
  (lint and pre-push hooks run before CI, and only one or two CI rounds, to stop diminishing returns).
- **fact today:** `Checks` runs after `implement`, with a fix loop; CI fixes are capped (`max_ci_fixes`); `review` and
  classify are LLM sessions.
- **Gap:** let the implementing agent call the project's check command itself, as a tool with trimmed output, so most
  failures are fixed inside one session instead of a `Checks` round trip. Measure it with the stage insights that exist
  (attempts per stage, cost per stage).
- **Caution:** Spotify reports (via a QCon summary, unverified) that its judge was too rigid and blocked valid changes,
  and that it has no evals for the judge. Whatever fact adds as a judge needs its own evals first (v0.2 scorers).

### 3. Curated tool sets per step

- **Who:** Stripe (a central internal MCP server of nearly 500 tools; each agent gets a curated subset for its task),
  Spotify (deliberately few tools to limit unpredictable failures), Copilot Agent HQ (admins control which custom
  agents, tools and models exist).
- **fact today:** a step can list its tools (`Agent(tools=...)`, used by onboarding); the SDK has no registry of MCP
  tools; the planner's MCP server is a backlog item.
- **Gap:** a project-level list of tools and MCP servers, chosen per step, with nothing else reachable. It is the same
  idea as the backlog's "agent cannot read GitHub" rule, applied as a positive list: the safest agent is one whose tools
  are named.
- **Fit:** high for the security epic; do it with it.

### 4. Warm sandboxes and fast start (feeds the Daytona spec)

- **Who:** Stripe (a pre-warmed pool of devboxes, ready in about 10 seconds, quarantined so no confirmation prompts are
  needed), Ramp (sandboxes rebuilt every 30 minutes, warm for speed).
- **fact today:** the runner builds sandbox images at version load; a light workspace exists for planning; no pool of
  warm environments.
- **Gap:** for a cloud pool, decide up front whether to keep warm sandboxes or snapshots (Daytona and similar offer
  them), how often to rebuild them, and what a run's start latency should be. Put the number in the pool spec, and
  record start latency per run so Insights can show it.

### 5. Visual proof of the work: screenshots, previews, computer use

- **Who:** Cursor (cloud agents get a desktop and browser, computer use), Ramp (before and after screenshots, live
  previews), Warp ("agents prove their work with computer use").
- **fact today:** idea only (`17-future-ideas.md`, review evidence and extra gates).
- **Gap:** for UI projects, a step that runs the app, captures screenshots of the affected screens and attaches them to
  the PR. fact's own `web/` has Playwright scenarios, so it could dogfood this first.
- **Fit:** medium; large and project-specific. Dogfood before generalizing.

### 6. Review of PRs fact did not write, and fixing findings before posting

- **Who:** Cursor Bugbot (reviews PRs, autofix, org-wide rules in Automations), Devin Review (can fix its own findings
  before they are posted, a setting separate from replying to the bot), Factory Code Review (saved searches as inbox
  tabs; Fix, Auto-fix, Auto-merge per PR).
- **fact today:** review happens inside a run, on fact's own change set. A person's PR is never reviewed by fact.
- **Gap:** a workflow started by a PR event (see 1) that reviews any PR and comments, optionally pushing a fix to its
  own branch only. Natural first user: fact reviewing Dependabot and human PRs on its own repository.

### 7. Start work from Slack (and later mobile)

- **Who:** Stripe (start a Minion from Slack), Ramp (Slack, web, extension), Cursor (web, iOS), Copilot (mobile, `/task`
  in chat).
- **fact today:** the UI and GitHub labels. Slack and Discord are notification ideas; `@fact` comment trigger is M11.
- **Gap:** a Slack message that creates a draft or task, and a thread that follows the run. Overlaps the notifications
  item in Next. Low priority until the site is live.

### 8. Secret redaction: harden what exists (next security batch)

- **Who:** Warp advertises secret redaction and zero data retention; Factory advertises audit logs and no training on
  data.
- **fact today:** a basic scrubber exists (`core/src/fact/core/scrub.py`, checked 2 Dec): on read only, applied to the
  step log and transcript streams an anonymous visitor gets; storage keeps the truth. It masks the exact values of the
  API's own secrets plus a short list of vendor-prefixed patterns (GitHub, Anthropic, AWS, PEM private keys), with no
  entropy detection, and says itself it is not a guarantee.
- **Gap, to confirm per surface:** whether the same scrub covers every other place a secret can land and an anonymous or
  wider audience can read it: artifacts and diffs, PR and issue comments fact posts, notification text, the run's
  outputs, and what a signed-in viewer without write rights sees. Also whether the run's own tokens (the per-run GitHub
  token, the harness credential in the sandbox) are in its exact-value list, since those are the ones an agent can
  print, and whether scrubbing should happen before storage for what is posted outside fact (a GitHub comment cannot be
  scrubbed later). Hugely important for a public project, so first in the next security batch, as a hardening of the
  planned basic version.

### 9. Fleet-wide changes: one change across many repositories

- **Who:** Spotify (Fleetshift: a migration applied over thousands of repos, progress tracked fleet-wide, a Backstage
  catalog for context), Warp ("factories span repositories").
- **fact today:** a project can span repositories and a change set can have several PRs (multi-repo change sets are
  M11); there is no "apply this to N repositories" fan-out with a rollup.
- **Gap:** a parent task that spawns one run per repository and shows a table of results. Later; matters for users with
  many small repos.

### 10. Event sources beyond GitHub issues

- **Who:** Ramp (Sentry, Datadog, LaunchDarkly, Buildkite), Factory (PagerDuty, Sentry, Jira, Notion), Devin (Slack,
  Linear, Jira).
- **fact today:** GitHub Issues; Linear in the spec; bug and feedback sources in `17-future-ideas.md`; `type:incident`
  aliases to `bug`.
- **Gap:** an error from Sentry becoming a `fact:idea` or planned task with the stack trace attached (from a trusted
  source). Ties to the `type:incident` decision in the backlog.

### 11. Knowledge that builds up from runs

- **Who:** Devin (turns a successful session into a reusable playbook; consolidates knowledge entries; DeepWiki
  generates architecture diagrams per repository), Spotify (context engineering as a discipline: prompts per migration),
  Warp (self-improvement PRs on the factory definition).
- **fact today:** `learn()` in `standard`; the code-discovery tool and Dolt are in future ideas; self-improvement is
  v0.2.
- **Gap:** playbook from a good run: a `.fact/` PR that adds or changes a prompt, written by an agent from a run's
  transcript and reviewed by a person. This is the smaller first step of self-improvement and needs no scorer.

### 12. Health view for automations

- **Who:** Factory (automation statuses Active, Paused, Degraded, Failed with a reason, a 7-day success rate, an events
  feed; email on first failure then a daily digest).
- **fact today:** scheduled tasks exist; failures hold a task (`failure_cap`) and notify; there is no per-schedule
  health page.
- **Gap:** small. A schedule's success rate and last runs on its page; automatic pause with a stated reason.

### 13. Holdout scenarios and simulated dependencies (long term)

- **Who:** StrongDM (scenarios kept outside the codebase so agents cannot game them, scored by how well a run satisfies
  a user's expectation instead of pass or fail; behavioural clones of third-party services so agents can test at
  volume).
- **fact today:** nothing. Benchmarks (v0.2) replay past tasks; Warp's benchmark tasks carry a "do not look up the
  shipped implementation" guard.
- **Gap:** holdout checks the implementing agent cannot read. A cheap form exists today: a `Script` check in the
  workflow whose test files live in a location the implementing session's tools do not reach. Worth a note when the
  trusted-inputs and tool-list work is done, because the same boundary makes it possible.

## What not to chase

- **Certifications, SSO/SCIM, seats, zero-data-retention contracts.** Warp and Factory lead with them; the brand
  research already decided fact answers security by showing the code instead.
- **A foreman that chats.** Already decided against (the 26 Nov note: structured run page, workflows as code).
- **Dark-factory spending.** One report quotes about $1,000 per engineer per day in tokens for StrongDM's setup
  (unverified). fact's per-PR cost figure, once it is a headline (backlog, Insights phase 2), is the answer to "is it
  worth it".

## Suggested next steps

1. Fold 3 (tool lists) and 8 (secret redaction hardening, first in the batch) into the security epic.
2. Spec 1 (event triggers and stock automations) next to the Daytona pool work; they share the trigger and environment
   questions.
3. Put 4's questions (warm pool, snapshots, start latency) into the pool spec.
4. Try 2 (verify tool) as an experiment on fact's own `standard` workflow: fact already has experiments and stage
   insights to judge it.
5. Keep 5, 6, 9, 11 and 13 in the backlog's Next and Later sections as listed.

## Sources

- Stripe Minions: [ByteByteGo](https://blog.bytebytego.com/p/how-stripes-minions-ship-1300-prs),
  [InfoQ](https://www.infoq.com/news/2026/03/stripe-autonomous-coding-agents), [Stripe blog part
  2](https://stripe.dev/blog/minions-stripes-one-shot-end-to-end-coding-agents-part-2),
  [MintMCP](https://www.mintmcp.com/blog/stripe-minions-explained)
- Ramp Inspect: [Modal](https://modal.com/blog/how-ramp-built-a-full-context-background-coding-agent-on-modal),
  [Pragmatic Engineer](https://newsletter.pragmaticengineer.com/p/why-ramp-built-inspect), [Ramp
  support](https://support.ramp.com/inspect-overview), [Open-Inspect](https://github.com/ColeMurray/background-agents)
- Spotify Honk: [part 1](https://engineering.atspotify.com/2025/11/spotifys-background-coding-agent-part-1), [part
  2](https://engineering.atspotify.com/2025/11/context-engineering-background-coding-agents-part-2), [part
  3](https://engineering.atspotify.com/2025/12/feedback-loops-background-coding-agents-part-3), [InfoQ on the
  rewrite](https://www.infoq.com/news/2026/03/spotify-honk-rewrite)
- Background agents overview: [Ona white paper](https://ona.com/files/background_agents_white_paper.pdf), [Ona
  guide](https://ona.com/guides/background-agents)
- Cursor: [Cloud Agents docs](https://cursor.com/docs/cloud-agents), [Bugbot](https://cursor.com/docs/bugbot),
  [Automations (Help Net Security)](https://www.helpnetsecurity.com/?p=360480)
- Devin: [release notes 2026](https://docs.devin.ai/release-notes/2026), [Advanced
  Mode](https://docs.devin.ai/product-guides/advanced-mode)
- GitHub: [Agent HQ](https://github.blog/news-insights/company-news/welcome-home-agents/), [mission control
  changelog](https://github.blog/changelog/2025-11-27-a-mission-control-to-assign-steer-and-track-copilot-coding-agent-tasks/)
- Warp: [Oz platform](https://docs.warp.dev/platform/overview.md), [scheduled
  agents](https://docs.warp.dev/platform/triggers/scheduled-agents.md), [software factory build
  guide](https://www.warp.dev/blog/software-factory-build-guide)
- StrongDM and the dark factory: [Simon Willison](https://simonwillison.net/2026/feb/7/software-factory/), [Rywalker
  notes](https://rywalker.com/research/strongdm-factory), [Tessl
  pattern](https://tessl.io/patterns/agentic-development-workflow/dark-factory/)
