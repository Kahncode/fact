# fact's documentation

What is where. Read the part your task needs, not all of it. Everything here is for people and agents to read: no code, script or test depends on it.

| Folder | Holds | Start at |
| --- | --- | --- |
| [spec/](spec/README.md) | What fact should be, built or not: one page per area, the [glossary](spec/glossary.md) and the [backlog](spec/backlog.md) | [spec/README.md](spec/README.md) |
| [as-built/](as-built/README.md) | How the code works today: the components and one page per part | [as-built/README.md](as-built/README.md) |
| `adr/` | Decisions that are hard to reverse, one short file each (below) | this page |
| [guides/](guides/development.md) | How to work on fact, run it and deploy it (below) | this page |
| [design/](design/README.md) | How the web app looks: tokens, components, patterns, the master mockup of every screen | [design/README.md](design/README.md) |
| [brand/](brand/README.md) | Who fact is and how it talks; [voice.md](brand/voice.md) before writing text people read | [brand/README.md](brand/README.md) |
| `research/` | Dated findings, not kept current (below) | this page |

The rules a change to a package must follow are in that package's README. The rules for every change are in [`AGENTS.md`](../AGENTS.md).

## Where a new fact goes

- What fact should do, and why a person chose it: the spec page of the area.
- How the code does it, and why it was built that way: the as-built page of the part.
- A decision that is hard to reverse, surprising without context and the result of a real trade-off: an ADR, linked in one line from the page it explains.

A reason is a short paragraph directly under what it explains. Never append to a list of decisions: runs work in parallel, and they all conflict on the end of a shared list. Keep one fact per paragraph for the same reason.

## Guides

Working on fact:

- [Development](guides/development.md): prerequisites, setup, the GitHub App, repository layout, stack, versions
- [Commands](guides/commands.md): every command, by what you are doing
- [Testing](guides/testing.md): fact's testing rules
- [Dependencies and tools](guides/dependencies.md): where a dependency comes from, downloaded once and ahead
- [Naming](guides/naming.md): how to name anything, and every rename
- [Planning](guides/planning.md): where decisions are written and how a planning session publishes
- [Writing issues](guides/issues.md): what an issue holds, its labels, size and dependencies
- [Dogfooding](guides/dogfooding.md): running fact on its own tasks

For a project that uses fact:

- [Script steps](guides/script-steps.md): a command of the project as a workflow step
- [GitHub runner setup](guides/github-runner-setup.md): runs on GitHub-hosted runners

The hosted factory:

- [Deploy](guides/deploy.md): every step, in order, with [the accounts](guides/deploy-accounts.md), [Railway](guides/deploy-railway.md) and [the service variables](guides/deploy-railway-variables.md)
- [Connect a runner](guides/connect-a-runner.md)
- [Operate it](guides/operate-hosted.md): the kill switch, backup and recovery
- [Deploy the demo](guides/deploy-demo.md)

## Decisions (ADRs)

Read the ones covering an area before changing it. An ADR is never rewritten: a new one supersedes it.

- [Temporal as the workflow engine](adr/2026-11-24-temporal-as-the-engine.md), 2026-11-24
- [Workflows call activities by name, through a contract in fact.core](adr/2026-11-25-activity-contract-by-name.md), 2026-11-25
- [Runs are pinned to the version they started on](adr/2026-11-25-pinned-runs-worker-versioning.md), 2026-11-25
- [Cloud on Railway and Supabase, with Temporal self-hosted](adr/2026-11-27-cloud-on-railway-and-supabase-with-self-hosted-temporal.md), 2026-11-27
- [The framework owns the lifecycle, the project owns the graph](adr/2026-11-27-framework-owns-the-lifecycle-project-owns-the-graph.md), 2026-11-27
- [An unknown cost is NULL, never 0 and never estimated](adr/2026-11-27-unknown-cost-is-null.md), 2026-11-27 (superseded)
- [The worker never runs where the agent runs](adr/2026-11-28-the-worker-never-runs-where-the-agent-runs.md), 2026-11-28
- [Runs never move to another version](adr/2026-11-29-runs-never-move-to-another-version.md), 2026-11-29 (superseded)
- [fact builds its own Temporal server, for its authorizer](adr/2026-11-30-temporal-server-with-own-authorizer.md), 2026-11-30
- [URLs are namespaced, never reserved](adr/2026-11-30-urls-are-namespaced-never-reserved.md), 2026-11-30
- [Access comes from GitHub, one way](adr/2026-12-02-access-comes-from-github-one-way.md), 2026-12-02
- [History is never unlinked or deleted](adr/2026-12-02-history-is-never-unlinked-or-deleted.md), 2026-12-02
- [Harnesses are programs in the sandbox, behind a protocol](adr/2026-12-03-harnesses-are-programs-in-the-sandbox.md), 2026-12-03
- [Secrets are scrubbed where text is written](adr/2026-12-03-secrets-are-scrubbed-where-text-is-written.md), 2026-12-03
- [Secrets come from the runner; fact stores none](adr/2026-12-03-secrets-come-from-the-runner-fact-stores-none.md), 2026-12-03
- [A project's code never runs in a factory process](adr/2026-12-04-project-code-never-runs-in-the-factory.md), 2026-12-04
- [Choosing the workflow is a project hook](adr/2026-12-10-workflow-routing-is-a-project-hook.md), 2026-12-10
- [Projects share workflows by extending a base](adr/2026-12-13-projects-extend-a-base.md), 2026-12-13
- [A version drains for a day](adr/2026-12-19-a-version-drains-for-a-day.md), 2026-12-19
- [A cost no harness reports is estimated from a price table](adr/2026-12-27-a-cost-no-harness-reports-is-estimated-from-a-price-table.md), 2026-12-27

## Research

- [Software factory UX](research/2026-11-software-factory-ux.md), 26 Nov 2026
- [Features fact may be missing](research/2026-12-software-factory-feature-gaps.md), 2 Dec 2026
- [Decision models](research/decision-models.md), 24 Dec 2026
- [Steering a running agent](research/2026-12-steering-a-running-agent.md), 10 Dec 2026
