# Runner pools

A runner pool is the named capacity a project's runs execute on. This page covers who owns a pool, what a project says about it, what its machines decide, and how a pool is paused. The run queue, slots and caps are in [scheduling](scheduling.md).

## Pools and runners

A pool is configuration, not a process: a name and its cap, `max_concurrent_runs`, in the project's `.fact/project.yaml`.

A pool belongs to one project or one organization and serves no one else, since its owner pays for its compute and usage. Until organizations have config of their own, every pool is a project's or the factory's.

The factory's own pools serve only the factory project, `_factory`. They are entries of `pools` in the factory settings, each a name and `max_concurrent_runs` and nothing else.

A project declares any number of pools by name, for machines in two places for example, and names the one its runs use as `runner_pool`.

A pool is keyed `<project>/<pool>` everywhere: its pause, capacity, heartbeats, tokens and queues. A name is unique within its project.

A pool takes any number of runners, one per machine, each with its own machine id. Adding a machine scales the pool, and the cap covers all of them together.

A runner is one process that serves one or more pools, each with its own token. One machine therefore runs one runner for every project it serves.

### A machine's slots are shared fairly

A runner has one number of slots, the runs its machine takes at once, each in a sandbox of its own. Every pool it serves uses any free one, so no slot is idle while one of them has work.

- When several pools have work, the next free slot goes to the pool with the fewest runs on that machine, then to the one given a slot longest ago.
- A run going on is never interrupted for another pool. A pool that gets work again waits for a run to end, or to give its slot back in a long wait.
- Each pool's `max_concurrent_runs` still applies.
- A pool with no work never delays another's.

Why shared: slots say what the machine can hold, and a person's projects are rarely all busy at once. A number per pool left slots idle beside waiting work, and had to be divided again with each project added.

Why no guaranteed slot: one would stay empty whenever its project is quiet. A project whose neighbours all have long runs waits for the first of them, which is accepted until someone needs more.

A pool's tokens are stored hashed in the database.

A project runs only while a long-lived runner of its pools is connected, since its workflows run there. Otherwise the scheduler holds it, saying none is connected.

A runner offers slots for a project only while it runs that project's workflows. Until then, and whenever it stops, it says why, and the project's banner shows it.

Why: a runner's heartbeat alone proves only that its process is up. Tasks started on one that does not run the project would wait for nobody.

`fact runner join` enrols a machine: [connecting a runner](connecting-a-runner.md). `fact dev` starts a runner itself.

## A runner decides how it runs a pool

A project's pool says only what the factory needs to schedule it: its name and its cap. A pool of [GitHub runners](github-runners.md), which no machine serves, also says so, with its runner workflow and its job deadline margin.

Everything about running the pool on a machine is the runner's, in its own settings. `runner.slots` in the machine's `fact.yaml` is the machine's slots, 1 by default. `runner.pools` has one entry per pool it serves:

| Setting | Meaning |
| --- | --- |
| The pool | `<project>/<pool>` |
| Its token | The name of the variable holding it, never the token |
| `type` | `docker` (the default: one hardened container per run) or `local` (on the host, with no sandbox and no sandbox image) |
| Sandbox limits | `memory`, `cpus`, `pids` and `run_args`, for `docker` |

A factory pool is the exception: a runner always runs it as `docker`, behind the [inference proxy](sandboxes.md#the-inference-proxy).

### Why the runner

A project's admin approves a machine by making a pool token for it, and withdraws it by revoking the token. That is the whole trust decision, so the factory does not check how the machine runs the pool.

What runs on a machine is its owner's risk, and its resources are its owner's, so the limits and the machine's `docker run` arguments are the owner's too. A workflow's own arguments are refused when they weaken the isolation, unless the owner allows it: [sandboxes](sandboxes.md).

The safety that depends on how a pool runs stays with the runner: an agent's permission checks are off only where the runner runs the pool `docker`.

The project does not declare how machines run its pool for the factory to refuse the others, because the token already decided.

### What passes between them

A runner reads no setting of a pool from the factory, and no route offers one. It serves exactly the pools its entries name, and asks the API only for its pools' projects.

Its heartbeat says its slots and the free ones, and per pool how it runs the pool and the pool's own runs. Settings shows them in the runner's row. A project sees that other projects use the rest of the slots, never which: its admins may have no access to them.

A runner always presents pool tokens. The factory's own credential is never a runner credential and serves no pool: the factory would otherwise serve projects' pools, against [project isolation](project-isolation.md).

In development only, `fact dev` makes a token for each of the factory's own pools at its start and gives it to the runner it starts, so a fresh checkout runs onboarding with no setup.

A project's pool, fact's own included, is served only by a runner enrolled with that pool's token, on a developer's PC as anywhere.

A deployed factory has no `fact dev`: every runner is enrolled by hand.

## A runner pool can be paused

Usage limits are a runner's business, never the factory's. The factory stores no usage window, and never reads, stores or hands out a Claude credential.

The factory stores one fact per pool, a pause: until when, why, and who set it. A pool is unavailable while it is paused.

`start_next` starts no new task in an unavailable pool. The hold says who paused it and until when, in the scheduler's preview and in the pool's listing. A run a person starts is not held by a pause.

### What a pause holds

A run already going stops at its next step that needs the runner: an agent session, a check, a setup. It goes into a [long wait](runs.md#long-waits), giving back its slot and its workspace, and asks for a slot again. `start_next` grants none until the pause ends, then serves the runs waiting before any new task.

Why every step and not agent sessions alone: one rule, and a person who pauses a pool can empty a machine quickly.

A step that is running finishes. A pause never interrupts a session, which would lose the turn and pay for it twice.

Work that needs no runner goes on: waiting for CI, reading reviews, merging.

Two runs are not held, since a person asked for them knowing of the pause: one a person started while the pool was already paused, and a planning or onboarding session, which a person is waiting on.

A restart is held. It is the run an upgrade, or the recovery of a lost run, starts in place of one it stopped: the factory's own start, so no person chose to spend. It takes its slot as the scheduler's runs do, waits for the pause like any run it holds, and begins once the pause ends, with its branch, PR and handoff note kept. Another pool's restarts are not held by this one.

Why: a person's start passes a pause because a person weighed it. A restart carries no such choice, and starting it through a pause spends the account's reserve the pause protects.

The run's page and the runs list say what holds it and until when. There is no notification per run: the project's banner says the pool is paused.

The end of a pause is caught by the next scheduling pass: a task sync, or a person clearing it. It starts new tasks and grants the slots held.

### Who pauses

A runner of the pool pauses it with its pool token. An admin of the pool's project, or a factory admin, pauses and resumes it. A project admin does so in Settings, a factory admin does so for the factory's pools in Admin.

A person's pause has no end: it lasts until a person resumes it. Only a runner's pause has a time.

A runner may only move a pause's end later, never earlier, so a stale sender cannot reopen a pool.

A person's Resume clears a runner's pause too.

### Pool pause, not account usage in the factory

The pause is one value per pool, written by the party that can see the usage, so another sender cannot undo it.

Usage reported in heartbeats would not hold: the worker generations of a machine share it, and an older one's report would reopen a paused pool.

### The Claude usage reserve

Every runner process on a machine, a draining generation's included, learns its account's windows from the stream of each agent step it runs, and pauses from them.

With `claude.usage_source: login`, the newest generation's runner also reads the usage endpoint with the machine's own Claude Code login, at most every 5 minutes. The token agents run with cannot read it, so the person declares that the login is the same account.

When a window reaches the share left to the person (`claude.reserve`), the runner pauses every pool it serves, since they share the machine's account. The five-hour window counts as reached at 90%, the weekly ones at 95%.

The pause lasts until that window's reset plus 90 seconds. The runner neither reads nor writes until then.

Runners on other machines signed in to the same subscription see the same windows in their own steps and pause their own pools, so pools are never linked in configuration.

The `claude.*` settings are the machine's own, read from its `fact.yaml`, `.env` and variables, never from the hosted factory.

The reserve is the share left so that runs in progress can finish.

With an API key nothing is read and nothing pauses.

### A refused session waits and resumes

A session the account refuses is saved, the runner pauses its pools until the reset, and the run waits like any run the pause holds. After it, the same session resumes where it was.

When the harness gives no reset time, the pause lasts an hour. A session refused again waits again.

It is not a failure: nothing counts toward the failure cap, and no notification is sent. Why: the work is sound and only the account is short, so failing would throw a session away and could hold the task for a person.

This is the framework's, for every harness that reports a refusal, so no workflow handles usage. The reserve makes a refusal rare, and with overage credits it does not happen.

## Budgets

A project may set `budget_usd_per_day` in its `.fact/project.yaml`. None set: no limit.

What counts is the cost its runs' steps reported since 00:00 UTC, dry, scoring and benchmark runs included. A step with no known cost counts nothing, since a cost is never estimated ([unknown cost](../adr/2026-11-27-unknown-cost-is-null.md)), and the project's page says how many there were.

At 80% the project's admins get a warning. At 100% the project is held until 00:00 UTC, by the same rule as a paused pool: no new task starts, and runs going hold at their next step that needs the runner. A restart is held too, as by a pause. Only this project is held. A running session finishes, so a day can go over by what it costs.

The hold is a [project problem](project-problems.md), with one action for an admin: lift it for the rest of the day.

A budget never fails or stops a run. Work that is held costs nothing and loses nothing.

## On-demand compute and managed compute

GitHub runners and Daytona start compute per run, with nothing connected while a run waits days for a review. They cannot host a project's workflows, so such a project also needs a long-lived runner. Serving a project that has only on-demand compute is not designed.

Compute that fact hosts or pays for, a managed runner or a managed sandbox, serves one project and holds no fact secret.

Inference on managed compute goes through a proxy fact hosts, with a token per run, or through an egress proxy that adds the key, so the provider's key never enters the sandbox. Each customer's usage is metered and billed to them. The choice of proxy and the metering are not designed.

The factory's own agent sessions, onboarding first, run on the factory's inference, so they go through the runner's [inference proxy](sandboxes.md#the-inference-proxy) already.

Until billing exists, fact supports self-hosted runners only: compute and keys are the user's own.
