# Overview

What fact is, what it aims for, its parts, and what version 1.0 means.

fact is a software factory: a service that turns tracker issues into reviewed GitHub PRs with coding agents, across one or more repositories per project, with Temporal running every workflow durably.

## Goals

- It works on any git and GitHub project: an existing one, one that spans several repositories, and fact itself, its first project.
- Workflows are code that combines agents, deterministic tools and persistent data. They change constantly, and no change breaks a run in flight.
- Every step can be inspected: its logs, the agent's transcript, wall time, human wait time, tokens and cost.
- People review in GitHub PRs. The UI follows progress, sends a person to the PR, and says when something needs them.
- A planning loop turns ideas into specs and tracker tasks.
- Tasks come from a tracker through a modular task source: GitHub Issues first, Linear next.

fact emulates a large team of developers and works with the tools and practices such a team uses (branch protection, review, GitHub's merge queue). It never replaces them with its own.

## The parts

```mermaid
flowchart LR
    UI["Web UI"] --> API
    GH["GitHub: issues, PRs, checks"] -->|webhooks| API
    subgraph control["Control plane"]
        API["API"] -->|start, signal, query| T["Temporal"]
        CW["Control worker"] -->|polls| T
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

- **The control plane** is the API, the control worker, Temporal, the database and the artifact store. It does no compute and runs no project's code: the control worker runs the factory project's workflows only.
- **Runners** give runs their compute. They host their projects' workflows, run every step that touches a workspace, and connect out to the factory, never in ([runners](runners.md)).
- **The UI** is the product: everything fact does for a person happens there, over the API ([ui](ui.md)). The `fact` command only operates the machine a local factory or a runner runs on.

The same parts run hosted ([hosting](hosting.md)) or on one machine for developing fact. The local factory keeps its database in SQLite and the hosted one in Postgres, so the models use only column types both have.

Temporal is the engine because durable state, retries, timeouts and waits on a person come built in. Why: [Temporal as the engine](../adr/2026-11-24-temporal-as-the-engine.md).

Picking up work is not a Temporal workflow, and nothing ticks: the API starts the next task when an event makes it possible ([scheduling](scheduling.md)).

## Names

- A project's config is in `.fact/`, and the factory's settings are in `fact.yaml`.
- Labels start with `fact:`, and task branches are `fact/<issue key>`.
- People address fact on GitHub by its App's handle, `@sofact-dev`, because `fact` is taken there. Its posts come from `fact[bot]`.

## What 1.0 is

- fact is hosted in the cloud.
- fact is built by its own production factory, not by a local one ([upgrades](upgrades.md)).
- Its security is reasonable: the bar is the checklist in the [backlog](backlog.md), and model screening of untrusted content is part of it.
- fact's own project is public, read only.
- The SDK, its abstractions and the API are reviewed and committed, so breaking changes are rare and announced ([workflow versions](workflow-versions.md)).
- Compute and keys are the user's own: a person brings a runner, with its harness credentials on it.

Not in 1.0: spend limits, a cloud runner pool, tasks written by outsiders (1.0 runs maintainers' issues only), and organizations with pages, teams or config of their own.

From 1.0, fact runs other people's work on infrastructure it operates. Operating it well (backups, alerts, a kill switch, releases) and not breaking its users then matter more than new capability.

## Why fact and not an existing factory

fact owns its whole stack and borrows ideas from others. Warp's factory was the closest, and three things ruled it out: its control plane is always hosted, it runs Claude Code only with an API key or Bedrock and not a subscription, and its stages move on prose an LLM evaluates rather than on code.
