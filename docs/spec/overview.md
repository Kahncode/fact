# Overview

What fact is, what it aims for, its parts, and what version 1.0 means.

fact is a software factory: a service that turns tracker issues into reviewed GitHub PRs with coding agents, across one
or more repositories per project, with Temporal running every workflow durably.

## Goals

- It works on any git and GitHub project: an existing one, one that spans several repositories, and fact itself, its
  first project.
- Workflows are code that combines agents, deterministic tools and persistent data. They change constantly, and no
  change breaks a run in flight.
- Every step can be inspected: its logs, the agent's transcript, wall time, human wait time, tokens and cost.
- People review in GitHub PRs. The UI follows progress, sends a person to the PR, and says when something needs them.
- A planning loop turns ideas into specs and tracker tasks.
- Tasks come from a tracker through a modular task source: GitHub Issues first, Linear next.
- It scales: many projects, each with thousands of tasks and runs, cost the factory about what one does per unit of work
  ([Scale](#scale)).

fact emulates a large team of developers and works with the tools and practices such a team uses (branch protection,
review, GitHub's merge queue). It never replaces them with its own.

## The parts

```mermaid
flowchart LR
    UI["Web UI"] --> API
    GH["GitHub: issues, PRs, checks"] -->|webhooks| API
    subgraph control["Control plane"]
        API["API"] -->|start, signal, query| T["Temporal"]
        API --> DB[("Database")]
        API --> ART[("Artifact store")]
    end
    subgraph compute["Compute"]
        R["Runner"] --> SB["Run sandbox: clones, agents, checks"]
    end
    R -->|polls| T
    R -->|steps, logs, time, cost| API
    SB -->|push| GH
```

- **The control plane** is the API, the foreman, Temporal, the database and the artifact store. It does no compute and
  runs no workflow: every run is a project's, on its runners ([fact never computes for a
  project](../adr/2026-12-23-fact-never-computes-for-a-project.md)).
- **Runners** give runs their compute. They host their projects' workflows and fact's built-in ones, run every step that
  touches a workspace, and connect out to the factory, never in ([runners](runners.md)).
- **The UI** is the product: everything fact does for a person happens there, over the API ([ui](ui.md)). The `fact`
  command only operates the machine a local factory or a runner runs on.

The same parts run hosted ([hosting](hosting.md)) or on one machine for developing fact. The local factory keeps its
database in SQLite and the hosted one in Postgres, so the models use only column types both have.

Temporal is the engine because durable state, retries, timeouts and waits on a person come built in. Why: [Temporal as
the engine](../adr/2026-11-24-temporal-as-the-engine.md).

Picking up work is not a Temporal workflow, and nothing ticks: the API starts the next task when an event makes it
possible ([scheduling](scheduling.md)).

## Code depends one way

Inside a package, no two parts import each other, directly or through others. A lint rule refuses a loop in any package,
with no list of exceptions. Imports used only for types do not count, as they never run.

Why: parts in a loop cannot be changed, tested or understood apart, and agents write most of the code, so a rule nothing
checks erodes within days.

In the API package, from the outside in:

- **The routes** are the front door. They call the rest and only the app imports them, so what a route shares with other
  code lives outside the routes.
- **[The foreman](task-mirror.md#the-foreman)** closes, restarts and starts runs. It uses the sync; the sync never uses
  it.
- **The sync** reads the outside world into the database: tasks, PRs, schedules, people's access. It never starts a run,
  so starting one may use it.
- **The mirror's writes** save a task's change and send the notifications it causes. **Notifications** read the mirror.
  **The mirror's reads**, the stored tasks and what is computed from them, use neither.

## Scale

fact is built for many projects with thousands of tasks, runs and steps each, and for a history that only grows ([work
that was done is kept](../adr/2026-12-02-history-is-never-unlinked-or-deleted.md)). What it costs to run is a product
property, like correctness: the database's rows read and bytes sent, storage reads and writes, log volume, API calls to
GitHub and the providers, and connections.

- A request, an event (a webhook, a heartbeat, a run ending) or a pass of a loop reads what its answer needs, never a
  whole table. Its cost follows the size of its answer and stays flat as history grows.
- SQL selects, orders and limits; Python decides the rules over the rows it was given. A rule that needs more rows than
  a page reads either works on a stored value kept current when its inputs change, or reads a bounded page and accepts a
  less than perfect answer.
- A list a person sees is paged, and anything shown live is refreshed by hints and narrow reads, never by re-reading
  everything.
- Lists read for a decision select the columns it needs: a task's body, a transcript or a log is read only where it is
  shown or used.
- Polling is a last resort, as slow as it can be, and each poll is a narrow read.
- Something the factory repeats per event is counted: a change that multiplies reads, writes, log lines or storage calls
  per event is a regression, even when every answer stays right.

Why: the hosted factory runs on plans with quotas (database egress, log ingest, storage). The scheduler once read the
whole task mirror and every run on each pick and each Tasks page view; with one project and a few hundred tasks it went
over the database's egress quota. Fixing such a design late costs more than building it to scale.

## Names

- A project's config is in `.fact/`, and the factory's settings are in `fact.yaml`.
- Labels start with `fact:`, and task branches are `fact/<issue key>`.
- People address fact on GitHub by its App's handle, `@sofact-dev`, because `fact` is taken there. Its posts come from
  `fact[bot]`.

## What 1.0 is

- fact is hosted in the cloud.
- fact is built by its own production factory, not by a local one ([upgrades](upgrades.md)).
- Its security is reasonable: the bar is the checklist in the [backlog](backlog.md).
- fact's own project is public, read only.
- The SDK, its abstractions and the API are reviewed and committed, so breaking changes are rare and announced
  ([workflow versions](workflow-versions.md)).
- Compute and keys are the user's own: a person brings a runner, with its harness credentials on it.

Not in 1.0: spend limits, a cloud runner pool, tasks written by outsiders (1.0 runs maintainers' issues only), and
organizations with pages, teams or config of their own.

From 1.0, fact runs other people's work on infrastructure it operates. Operating it well (backups, alerts, a kill
switch, releases) and not breaking its users then matter more than new capability.

## Why fact and not an existing factory

fact owns its whole stack and borrows ideas from others. Warp's factory was the closest, and three things ruled it out:
its control plane is always hosted, it runs Claude Code only with an API key or Bedrock and not a subscription, and its
stages move on prose an LLM evaluates rather than on code.
