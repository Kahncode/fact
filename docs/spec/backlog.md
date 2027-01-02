# Backlog

What is not done and not yet planned, by horizon and then by theme. Work that is specced and tracked is a GitHub issue,
and this page never repeats one: open ideas are the issues labeled `fact:idea`.

Last checked against `main` and the tracker: 2026-12-16. Done work is not listed.

| Tag | Meaning |
| --- | --- |
| `no issue` | Nothing is filed: it cannot start until someone plans it |
| `#123` | The open issue that tracks it, named only where this page orders or gates it |
| `unverified` | Carried over without a check: verify, then file or delete |
| `needs you` | Waits for a person's decision or action |

## Road to 1.0

What 1.0 is, and what it leaves out, is in the [overview](overview.md). The big parts are operating the hosted factory
and committing the SDK and the API; security and the site gate going public. Items here are filed only when planned.

### Operate the hosted factory

| Item | Issue |
| --- | --- |
| Three environments: development, staging with a canary project, and production on a release a person cuts by tag ([hosting](hosting.md)) | no issue |
| Backup and recovery: one recovery drill with a person, another on staging once it exists ([operations](operations.md)) | #838, needs you |
| Alerting: accounts and variables for the error tracker, then the error report and the sanity reports ([telemetry](telemetry.md)) | #1049 and #1431 (need you), #1050, #1429, #1430 |
| Migrations expand, then contract, so a release can be rolled back and nothing stops every run; revisit the cap on draining generations ([upgrades](upgrades.md)) | no issue |

### fact builds itself on production

How we work with fact rather than a feature, and in 1.0 all the same ([upgrades](upgrades.md)).

| Item | Issue |
| --- | --- |
| A project runs on its newest compatible config, with a notice instead of an error when its newest one needs a later fact | no issue |
| fact's CI checks `.fact/` against the production release's SDK: it passes there, or its range excludes that release | no issue |
| Move fact's project to production, on its own pool, and retire the local pinned factory for fact's tasks | no issue |
| A break-glass runbook (roll back a release, restore, fix by hand), tried once on staging | no issue |
| Route issues between factories with `fact:factory-<name>` labels, so work that needs unreleased fact or risks the factory runs elsewhere ([hosting](hosting.md)) | no issue |

### Reasonable security

**Project isolation blocks external users** ([project isolation](project-isolation.md)). Its last part is that fact
computes for no project, so no runner reaches another project's namespace: [fact never computes for a
project](../adr/2026-12-23-fact-never-computes-for-a-project.md).

The rest of the bar for a hosted, publicly readable factory that runs maintainers' issues:

| Item | Issue |
| --- | --- |
| Egress allowlist for a project's own pools: a proxy with a default list that each project extends in `.fact/project.yaml`, which also refuses host and LAN addresses ([sandboxes](sandboxes.md)) | no issue |
| Edge protection beyond the one [rate limit](../guides/deploy-accounts.md#rate-limit): bot management, managed firewall rules, Turnstile on the signup form, caching of anonymous reads of public projects. Research best practices, then spec | no issue |
| Run Cloudflare's security skills over the site and the deployment before the public release, and fix what they find | no issue |
| Dependency and secret scanning on fact's repository | no issue |
| Review the trust rule: adopting a maintainer's push to a run's branch, and maintainers' comments in the agent's context (trusted authors only, put there by fact, never fetched by the agent) | no issue |
| At 1.0, `merge_all` becomes `merge` in fact's own workflow, so its sensitive paths wait for a person ([standard workflow](standard-workflow.md)) | no issue |

### Committed SDK, abstractions and API

| Item | Issue |
| --- | --- |
| Committed surfaces and deprecation ([workflow versions](workflow-versions.md)), built once 1.0 is feature complete | #842, #843, #844 |
| Tagged releases: a project's CI checks against a release and not fact's `main`, with release notes and versioned docs. Comes with the three environments | no issue |

### Quality and visibility

| Item | Issue |
| --- | --- |
| A docs website: SDK reference, writing a `.fact/`, setting up a runner | no issue |
| Sign-ups | no issue |
| The app's privacy policy and terms of service: pages, links and text. Nothing about either goes into the app before this | no issue |
| Runs that no worker serves are detected and recovered | #374 |

## Now

### Security: open to outsiders

The goal is a public project that takes issues and PRs from strangers, and a public site and API that survive bots. The
strategy is in [security](security.md).

- A maintainer approves an outsider's issue text, instead of runs taking maintainers' issues only. The text is pinned
  when the task is marked ready, and held again when an outsider edits it. `no issue`
- A workflow for outsiders' PRs. `no issue`
- Outsiders' text is screened by a classifier model, the best one for its price when the work starts, measured on fact's
  own inputs. Built with the first feature that reads that text ([security](security.md)). #273

### Reliability

- No check enforces "no function over 50 lines". Decide how to measure it, then check it in CI; never one task per
  function. `no issue`
- `type:incident` is read as `bug`. Give it a work type of its own only if incidents need their own workflow. `needs
  you`

## Next

### A cloud runner pool on Daytona

After 1.0, since compute is the user's own at first: sandboxes on demand instead of a machine. `no issue`

- Evaluate Daytona first; E2B, Modal and Fly Machines only if it falls short.
- It needs a pool type behind the runner interface (prepare, exec, teardown), images without a local Docker build, and a
  cost model that puts compute beside inference in the cost per PR.
- Questions for its spec: warm sandboxes, snapshots and start latency.

### Agent quality and planning

None of these has an issue.

- Reading a chat's replies aloud. Dictation came first.
- Chats of one project closed off from each other, so none can read another's [token](chat-access.md#accepted-for-now):
  a system user or a container each. It touches how the shared container starts, its clones, its harness logins and its
  cleanup. It matters once a project's members do not all trust each other.
- Planner follow-ups: talking a gate through, an MCP server so a local Claude Code session can hand work to fact and
  take it back, and unattended planning.
- A limit on the run queue, so open PRs and gates do not outgrow their reviewers.
- Automations started by an event: a GitHub event starts a workflow, with stock templates (dependency updates, flaky
  tests, stale PRs, CI fixed on `main`). It needs the rule on trusted inputs.
- A webhook that answers a gate, with a signed credential per gate and its caller in the audit log, and an outgoing
  webhook when a gate opens.
- A `verify` tool the implementing agent calls inside its session, with trimmed output. Try it as an experiment on the
  standard workflow.
- Curated lists of tools and MCP servers per step.
- Review of PRs fact did not write, and fixing its own findings before posting them.
- Starting work from Slack.
- `ChangeSet` takes the decision to ask for a review as a callable, with today's classify an optional library step.
- The design spec outside the code repository. Agents read a design newer than their task's plan and build toward it,
  and every design push churns `main`. Options: a design repository only planning workspaces clone, tasks written
  self-contained, or a service that holds the spec. Dolt and Beads are worth a look.

Several of these come from `docs/research/2026-12-software-factory-feature-gaps.md`.

### Runners and recovery

None of these has an issue.

- A harness's CLI checked before its project version is taken. Parked until a project ships its own harness command.
- Orphan control: an agent or a shell process that outlives a killed worker can start a second session in the same
  clone. The worker does not close its processes with it.
- `fact cleanup` on a local factory leaves Docker's build cache, which carries no label of fact's, as does a runner on
  Docker Desktop. A builder of fact's own would let them prune it and `reset` remove it. A rootless runner prunes its
  own ([operations](operations.md#what-is-kept-and-what-is-cleaned-up)).
- Recovery of a lost workspace, with work in progress pushed to `refs/fact/<run>/wip`, and several named workspaces in
  one run.
- `gh event listen` to wake runs and the mirror in local development without webhooks. Unknown: the resources it covers,
  its token type, the API behind it, its rate cost.

### Docker in a run

A project whose tests start containers (Testcontainers, a Compose file, a database for the test run) needs Docker inside
its sandbox, which has no Docker socket today ([sandboxes](sandboxes.md)).

- Never the runner's own daemon: its socket gives a run everything the runner's account holds, the pool tokens and
  harness secrets among them.
- A daemon of the run's own, inside its container (rootless Docker-in-Docker, or Podman), needs that container loosened:
  user namespaces, `/dev/fuse`, a looser seccomp profile, or `--privileged`. On a
  [rootless](connecting-a-runner.md#docker-on-a-linux-server) runner, `--privileged` grants only what the runner's
  account has, so an escape still lands in that unprivileged account: rootless is what makes this tolerable.
- A run's daemon would be torn down with the run, its images cached per pool as the repository cache is.
- Design it, and test it on a rootless runner, before planning it.

### The local factory in Docker

Run the pinned local factory as containers, as the Supabase CLI runs its stack: Postgres, Temporal, the API and one
worker container per generation, with the CLI a thin Docker client. #1126

- It removes pinned checkouts and their builds, process adoption and stop files, the host's Temporal, Node and Python,
  most Windows-only failures, and the gap between a local and a hosted factory. CI builds one image per commit of
  `main`, so a pin becomes a `docker pull`. Draining is unchanged.
- It costs a worker container that mounts the Docker socket, which is root on the host in effect. A `local` pool then
  needs an optional runner on the host, for projects that use host toolchains. A harness's credentials reach a runner
  container as environment variables or a mounted folder.
- Developing fact stays on the host, because a Windows source tree mounted into Linux containers is slow.
- With Postgres a service, SQLite could go from the factory. The tests are the cost: every run of them would need a
  Postgres, fact's own sandboxes included. Design that first. SQLite kept as a test-only backend is a transition, not an
  end state.
- Order: the factory in Docker first, then SQLite out, once sandboxes can give a test run a Postgres. The Windows CI job
  would then cover only the CLI and the host runner.
- It reverses an option rejected for the Docker socket ([the worker never runs where the agent
  runs](../adr/2026-11-28-the-worker-never-runs-where-the-agent-runs.md)), so taking it up needs a decision of its own.

### Product

None of these has an issue.

- **Notification rules**: which events notify whom and on which channel, and notifications addressed to a person (who
  started the run, or is assigned) instead of the whole project. Slack and Discord are later channels.
- **Quiet hours**: a span in which nothing but an error interrupts a person.
- **Reminders**: a second notification for a gate or a review nobody answered.
- **Chat on a running task**, not only on its gates: it would end by sending the run the agreed instructions, or with a
  [plan](planning-sessions.md#a-plan).
- Showing which workflow a task will get before it starts, by calling the project's `route` hook.
- A project that adds prompts to its base's instead of replacing a whole file.
- Review evidence on the PR: a Playwright screenshot of every screen the change touches, a preview link, a before and
  after diagram of the components touched, and findings of a static analyser such as SonarCloud with at most 3 fix
  passes. The files go to the artifact store and the PR links them. Screenshots first, on `web/`.
- Preview deploys as project steps, designed when a project needs them.
- Fleet-wide changes: one parent task fans out one run per repository, with a table of results.
- Event sources beyond GitHub, such as errors from an error tracker, bug databases or user feedback becoming idea tasks.
- A playbook from a good run: an agent drafts a `.fact/` PR from its transcript and a person reviews it.
- A health view per scheduled task: success rate, last runs, an automatic pause with its reason.
- Suspending a project: hidden, nothing loaded or scheduled, its history kept.
- A waiver for experimental use at sign-in: where it shows, acceptance per account, again on a change, and a legal read.
- Banning a person from fact: their sessions and [API tokens](access.md#api-tokens) stop at once. Removing their account
  on Supabase stops neither.
- An API token owned by a project, for a team's bot, that survives its maker leaving.
- A public list and search of showcase projects: who curates it, and what `/` shows a visitor who is not signed in.

### Insights, phase 2

- **First: charts follow what a run produced, not PR merges.** Not every workflow makes a change set. The run-end bars,
  merges per day and the autonomy shares count merged change sets and mislead for the others. Build them from the run's
  outputs, and show a chart only where it means something.
- Cost per PR as a headline: the median, split by size (S, M, L and XL at 100, 500 and 1,000 changed lines), the most
  expensive, split into compute and inference.
- Autonomy: the share of merged PRs with no human push; ratios as average, p50 and p90.
- PR cycle time per stage: start to PR, first review, merge.
- PRs opened against merged; runs by workflow, status, trigger and model; spend by who started it; tokens and cost per
  model per day.
- Use of tools, skills, MCP servers and hooks per session; a person's turns; files by language; commits and PRs per day.
- Releases marked on duration charts, a split by experiment variant, and insights per organization.
- Usage windows on Insights, with alerts at 80% and 100%.

### Managed inference

fact sells compute as *managed pools*: runners fact operates and bills, each pool bought by one project and serving it
alone, in its namespace, on its per-run credentials and under its budget ([fact never computes for a
project](../adr/2026-12-23-fact-never-computes-for-a-project.md)). It may run on the Daytona pool above. `no issue`

What fact-paid compute on a repository nobody vouched for needs comes with it:

- **The inference proxy.** The sandbox never holds fact's model credential. It holds an inference token, good for one
  run on one runner while the run is active, and reaches only a proxy container the runner starts, on a Docker network
  of its own with no route to the internet, the host or another sandbox (`internal`, gateway mode `isolated`, Docker
  28). The proxy swaps the token for the credential without intercepting TLS, and opens connections only to fact's
  allowlist: GitHub and the package registries, never a private, loopback or link-local address. Rejected: the proxy in
  the sandbox or in the runner's process, and one address with no token.
- **The run token limit.** `max_tokens_per_run`, 2,000,000 by default, counted by the proxy over a run's sessions:
  input, output and cache writes, not cache reads. At the limit the run's next request is refused and the run ends
  `stopped`, saying so, with nothing retried. It protects fact from a run it pays for and a stranger steers, as a budget
  protects an owner from their own spending.

## Later

| Item | What |
| --- | --- |
| Organization config | Pools, defaults and budgets as files in an organization's config repository, loaded and versioned like project config. An organization with one repository keeps them there. Secrets stay with the runners, and live state in the database |
| Skills from plugins in a run | The plugins a repository enables in `.claude/settings.json` work in fact's sandboxes. To settle: who installs them, since fact installs no tool at runtime. Until then a repository commits the skills it needs |
| A daily limit per harness | `budget_usd_per_day` on a harness value in code, such as `pi(budget_usd_per_day=5)`, for one billed per call. The factory counts it as the project's [daily budget](runner-pools.md#budgets), which still applies, and reaching it pauses that harness alone until 00:00 UTC. In code because no YAML file names a harness |
| Several accounts of one harness provider | Fallback from one account to another on a runner, possibly through a proxy such as dario |
| Billing | For other people's use of fact and for projects run for clients |
| People's avatars | Each person's GitHub avatar beside their login, in chats, instructions and gate answers. After 1.0 at the earliest; #652, closed, holds a plan |
| Mentions | Mentioning the App on an issue or a PR, outside a review, starts a session |
| Change sets over several repositories | The open questions are in [reviews](reviews.md) |
| Self-improvement | Runs that open PRs on fact's own workflows and prompts |
| Linear | The [task tracker](task-tracker.md) page holds the design; not scheduled |
| Holdout checks | Checks the implementing agent cannot read, and behavioural clones of third-party services |
| Temporal's Claude Agent SDK plugin | Evaluate it against the harness run as a subprocess |
| Dolt for context | Agent context in a version-controlled SQL database instead of markdown, so it can be queried, branched and diffed |
| Code discovery | A map of an app's domains and features, from static analysis and models, shown to people and given to agents |

### Generated logos

The app and the landing page show a logo that changes on a schedule, as Google's doodles do. The favicon and the App's
avatar stay the fixed logomark. Very low priority (#72).

- A recurring job asks an image model for variants, one a day or a week at a time.
- Each follows the brand book: a portrait in side profile facing right, pencil on warm paper, the sage accent, no text.
  The subject varies: a human, a cyborg, an animal, a robot, an object.
- Some days have a theme, from a curated calendar and from a model with web search: holidays, science and tech
  anniversaries, seasons. Never tragedies, elections, religious conflict or living people. A themed logo carries a
  one-line caption on hover.
- No person checks them. A vision model judges each one safe and on brand; a failed image is made again up to 3 times,
  then the day shows the logomark.
- Open: the image provider, storage and serving, and where the job runs.
