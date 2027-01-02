# fact never computes for a project

Extends [A project's code never runs in a factory process](2026-12-04-project-code-never-runs-in-the-factory.md) from a
project's code to all of its work. Every run of a project runs on a pool the project owns, in its namespace, with
credentials minted for that run, fact's built-in workflows included. fact hosts no compute of its own for projects, so
there is no factory project, no factory pool and no control worker.

A new project's first `.fact/`, and the fix of a config that does not read, are written by the person's own coding agent
from a prompt fact gives and docs fact publishes. AI edit stays, on the project's runner, once its `project.yaml` reads
and a runner is connected.

The factory project needed an exception wherever runs, pools, namespaces, tokens, access and the UI met it, and a second
project field on each run. Its pool was the one place fact paid for compute on repositories nobody had vouched for, and
the one reason a runner's Temporal token named a namespace that was not its project's.

## Managed inference

When fact sells compute, it does so as **managed pools**: runners fact operates and bills, each pool bought by one
project and serving it alone. A managed pool is a pool of that project like any other: in its namespace, on its per-run
credentials, under its budget, holding no secret of fact's. Only the machine's operator changes.

What only fact-paid compute needs comes with it: the inference proxy that keeps fact's model credential out of the
sandbox, and the run token limit. Both are designed in the [backlog](../spec/backlog.md) and never built before it.

## Considered options

- A factory project serving every project's setup and broken-config edits: the exceptions above, and a pool that runs
  untrusted repositories on fact's key.
- System workflows, with a run recording its project, its workflow's source and its pool, onboarding and broken-config
  edits on a pool of fact's: no factory project, but still a pool fact pays for and a control worker for its runs.
- Setup in a sandbox fact hosts, for people without a coding agent: fact's audience has one.

## Consequences

A project does nothing in fact until its `project.yaml` reads on its home and a runner of it connects: no setup session,
no AI edit before that. Onboarding is a page with a prompt and a checklist. fact's docs for agents and a check that
installs on its own are part of the product.

Scheduled fires and the restarts after an upgrade are done by each project's own runners, so the hosted factory is the
API, the task sync, Temporal and the stores. Only the API holds the GitHub App key.
