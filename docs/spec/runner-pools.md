# Runner pools

A runner pool is the named capacity a project's runs execute on. This page covers who owns a pool, what a project says
about it, what its machines decide, and how a pool is paused. The run queue, slots and caps are in
[scheduling](scheduling.md).

## Pools and runners

A pool is configuration, not a process: a name and, if it has one, its [cap](scheduling.md#caps), `max_concurrent_runs`,
in the project's `.fact/project.yaml`.

A pool belongs to one project or one organization and serves no one else, since its owner pays for its compute and
usage. Until organizations have config of their own, every pool is a project's.

The factory has no pool of its own: [fact never computes for a
project](../adr/2026-12-23-fact-never-computes-for-a-project.md).

A project declares any number of pools by name, for machines in two places or accounts of two people for example, and
its runs use all of them, by [priority](#a-projects-pools-have-priorities).

A pool is keyed `<project>/<pool>` everywhere: its pause, capacity, heartbeats, tokens and queues. A name is unique
within its project.

A pool takes any number of runners, one per machine, each with its own machine id. Adding a machine scales the pool, and
a cap covers all of them together.

A runner is one process that serves one or more pools, each with its own token. One machine therefore runs one runner
for every project it serves.

### A machine's slots are shared fairly

A runner has one number of slots, the runs its machine takes at once, each in a sandbox of its own. Every pool it serves
uses any free one, so no slot is idle while one of them has work.

- When several pools have work, the next free slot goes to the pool with the fewest runs on that machine, then to the
  one given a slot longest ago.
- A run going on is never interrupted for another pool. A pool that gets work again waits for a run to end, or to give
  its slot back in a long wait.
- A pool's `max_concurrent_runs`, where set, still applies.
- A pool with no work never delays another's.

Why shared: slots say what the machine can hold, and a person's projects are rarely all busy at once. A number per pool
left slots idle beside waiting work, and had to be divided again with each project added.

Why no guaranteed slot: one would stay empty whenever its project is quiet. A project whose neighbours all have long
runs waits for the first of them, which is accepted until someone needs more.

A pool's tokens are stored hashed in the database.

A project runs only while a long-lived runner of its pools is connected, since its workflows run there. Otherwise the
scheduler holds it, saying none is connected.

A runner offers slots for a project only while it runs that project's workflows. Until then, and whenever it stops, it
says why, and the project's banner shows it.

Why: a runner's heartbeat alone proves only that its process is up. Tasks started on one that does not run the project
would wait for nobody.

`fact runner join` enrols a machine: [connecting a runner](connecting-a-runner.md). `fact dev` starts a runner itself.

## A project's pools have priorities

A project's runs go to its pools in order of priority: `priority`, an integer each pool states in `.fact/project.yaml`,
higher first, 0 by default. A person who brings a friend's machines and Claude account to a project gives them their own
pool, with a higher priority than their own, so the friend's account is used first and theirs only once it cannot take
more.

Why pools and not runners ranked within one pool: a pool is the party that pays, and its pause is one value written by
the party that sees the usage ([Pool pause, not account usage in the
factory](#pool-pause-not-account-usage-in-the-factory)). Two accounts in one pool would pause each other.

See [A project's runs use all its pools, by
priority](../adr/2026-12-23-a-projects-runs-use-all-its-pools-by-priority.md).

### Strict priority

A slot goes to the highest priority pool that can take the run: a long-lived runner connected, [the harnesses the run
needs](#a-run-goes-to-a-pool-that-has-its-harnesses), not paused, a free slot advertised, under its own
`max_concurrent_runs` if it has one. A lower pool gets work only while every higher one cannot.

Why strict and not weighted: the point is to spend one party's capacity before another's, and a ratio would spend both.

Pools of equal priority form one tier. Its next run goes to the pool with the fewest of the project's runs holding a
slot, then to the one given a slot longest ago, the rule a machine's slots follow, so work spreads over both.

Each pool keeps its own cap, or none. The project has no cap of its own.

### A run goes to a pool that has its harnesses

A run is only given a pool whose machines can run its sessions. A friend's machine may have Codex alone, and a run that
needs Claude Code would stop there and pause the pool.

**What a run needs** comes from its workflow's code. Each session's harness is a fixed one, or [the first the machine
can use](harnesses.md#chosen-from-what-the-machine-has) of several. A pool fits when it has one harness for every
session. The worker reports this for each workflow and scorer with the project's version, since the API never runs
project code. A chooser the project wrote itself states nothing, so its run may go to any pool.

**What a pool has** comes from its runners' [heartbeats](connecting-a-runner.md#the-heartbeat). A pool has a harness
when every machine connected to it can sign in to it, by subscription or API key alike. A pool of [GitHub
runners](github-runners.md) has no machine to ask before a job, so it takes any run.

The rule holds at every grant, and for every run: scheduled, started by a person, a chat, a scorer, a benchmark. Among
the pools that fit, priority decides as always.

**When no pool fits**, the run waits and says which harness is missing, such as "No runner pool has Claude Code". A pool
that fits but is paused, full or not connected gives its own reason instead. A chat cannot start, and its composer says
the same.

A harness that turns out to be missing during a run is still a [runner configuration
error](#a-runner-configuration-error-pauses-its-pool): a harness named by a step's call, or a sign-in removed meanwhile.

**The machines of one pool have the same sign-ins.** When they differ, the pool counts as having only what they all
have, and the project shows a [problem](project-problems.md) that names the machine, what it lacks and `fact runner
configure`. Why not choose by machine: a pool is the unit the factory schedules, and the machine is picked by its
runners. Why a problem: otherwise work would silently stop going there. Machines with different accounts belong in
different pools.

### The pool is chosen at every grant

A run takes a pool when it is granted a slot: at its start, and each time it asks for its slot back after a [long
wait](runs.md#long-waits). A run [held by a pause](#what-a-pause-holds), of its pool or of every harness its next
session can use, gives back its slot and workspace, and is granted a slot in the next pool that can take it. The saved
session resumes there.

Why: the workspace is gone at that point, so nothing ties the run to its machine, and the work goes on with the account
that has usage left instead of waiting for a reset.

A run that holds a workspace never changes pool or machine.

A session resumes on the new pool when its harness can resume it there. Otherwise the next agent step starts a new
session from the run's handoff note: a move to another harness, on another pool or [on the same
one](#a-paused-harness-and-the-run), or a resume another account refuses. It is best effort, and starting over is
accepted.

### No preemption

A pool that becomes free never takes a run from a lower one. A run on a lower pool moves only when it next gives its
slot back on its own.

Why: interrupting a step loses its turn and pays for it twice, as with a pause.

### Runs past the cap follow the same order

A person's start, and a run a person waits on (planning, AI edit, a gate's chat), take the highest priority pool with a
connected runner that is not paused, among those that [have its
harnesses](#a-run-goes-to-a-pool-that-has-its-harnesses). They still ignore its cap and its advertised slots. When every
pool is paused, they take the highest with a connected runner, as a single paused pool does today.

Why skip a paused pool here: with several, the paused one is the account near its limit, and another account can serve
the person at once.

### What a pool's runs record

Each step records the pool and the machine it ran on, so a run's cost can be summed per pool, such as what a friend's
account paid.

### A pool is trusted with its whole project

A pool token reaches every run of its project, not only the runs on its pool. The admin who adds a pool trusts its
machines with the whole project.

Why: every long-lived runner of the project runs its workflows, all runs included, so a token narrowed to one pool's
runs would protect nothing.

A pool has no budget of its own. The project's daily budget covers all its pools, and the party behind a pool limits
what it gives with its own runner: its slots, its usage reserve, its key's limit at the provider, or pausing the pool.

### Still open


## A runner decides how it runs a pool

A project's pool says only what the factory needs to schedule it: its name and any cap. A pool of [GitHub
runners](github-runners.md), which no machine serves, also says so, with its runner workflow and its job deadline
margin.

Everything about running the pool on a machine is the runner's, in its own settings. `runner.slots` in the machine's
`fact.yaml` is the machine's slots, 1 by default. `runner.pools` has one entry per pool it serves:

| Setting | Meaning |
| --- | --- |
| The pool | `<project>/<pool>` |
| Its token | The name of the variable holding it, never the token |
| `type` | `docker` (the default: one hardened container per run) or `local` (on the host, with no sandbox and no sandbox image) |
| Sandbox limits | `memory`, `cpus`, `pids` and `run_args`, for `docker` |

### Why the runner

A project's admin approves a machine by making a pool token for it, and withdraws it by revoking the token. That is the
whole trust decision, so the factory does not check how the machine runs the pool.

What runs on a machine is its owner's risk, and its resources are its owner's, so the limits and the machine's `docker
run` arguments are the owner's too. A workflow's own arguments are refused when they weaken the isolation, unless the
owner allows it: [sandboxes](sandboxes.md).

The safety that depends on how a pool runs stays with the runner: an agent's permission checks are off only where the
runner runs the pool `docker`.

The project does not declare how machines run its pool for the factory to refuse the others, because the token already
decided.

### What passes between them

A runner reads no setting of a pool from the factory, and no route offers one. It serves exactly the pools its entries
name, and asks the API only for its pools' projects.

Its heartbeat says its slots and the free ones, and per pool how it runs the pool and the pool's own runs. Settings
shows them in the runner's row. A project sees that other projects use the rest of the slots, never which: its admins
may have no access to them.

A runner always presents pool tokens. The factory's own credential is never a runner credential and serves no pool: the
factory would otherwise serve projects' pools, against [project isolation](project-isolation.md).

A project's pool, fact's own included, is served only by a runner enrolled with that pool's token, on a developer's PC
as anywhere.

A deployed factory has no `fact dev`: every runner is enrolled by hand.

## A runner pool can be paused

Usage limits are a runner's business, never the factory's. The factory stores no usage window, and never reads, stores
or hands out a Claude credential.

The factory stores one fact per pool, a pause: until when, why, and who set it. A pool is unavailable while it is
paused. It stores the same fact per [harness of a pool](#a-usage-limit-pauses-a-harness-not-the-pool), for an account's
usage alone. A [daily budget](#budgets) pauses harnesses too, with nothing stored.

`start_next` starts no new task in an unavailable pool. The hold says who paused it and until when, in the scheduler's
preview and in the pool's listing. A run a person starts is not held by a pause.

### What a pause holds

A run already going stops at its next step that needs the runner: an agent session, a check, a setup. It goes into a
[long wait](runs.md#long-waits), giving back its slot and its workspace, and asks for a slot again. `start_next` grants
none until the pause ends, then serves the runs waiting before any new task.

Why every step and not agent sessions alone, as for a paused harness: one rule, and a person who pauses a pool can empty
a machine quickly.

A step that is running finishes. A pause never interrupts a session, which would lose the turn and pay for it twice.

Work that needs no runner goes on: waiting for CI, reading reviews, merging.

Two runs are not held, since a person asked for them knowing of the pause: one a person started while the pool was
already paused, and a chat (planning, AI edit), which a person is waiting on.

A restart is held. It is the run an upgrade, or the recovery of a lost run, starts in place of one it stopped: the
factory's own start, so no person chose to spend. It takes its slot as the scheduler's runs do, waits for the pause like
any run it holds, and begins once the pause ends, with its branch, PR and handoff note kept. Another pool's restarts are
not held by this one.

Why: a person's start passes a pause because a person weighed it. A restart carries no such choice, and starting it
through a pause spends the account's reserve the pause protects.

Once it has stopped, the run reads [Paused](runs.md#a-paused-run) everywhere, with what holds it and until when. There
is no notification per run: the project's banner says the pool is paused.

When a pause ends, at its time or because a person cleared it, fact [starts new tasks and grants the slots
held](scheduling.md#a-hold-that-ends-by-itself), without waiting for a sync pass.

### Who pauses

A runner of the pool pauses it with its pool token. An admin of the pool's project, or a factory admin, pauses and
resumes it, in the project's Settings.

A person's pause has no end: it lasts until a person resumes it. A runner pauses only a harness, for usage, and its
pause has a time. A pause for a [runner configuration error](#a-runner-configuration-error-pauses-its-pool) has no end
either.

A runner may only move a pause's end later, never earlier, so a stale sender cannot reopen a harness.

A person resumes a pool and each of its paused harnesses apart. Nobody pauses a harness by hand.

### A usage limit pauses a harness, not the pool

When an account reaches its [reserve](#the-usage-reserve) or [refuses a
session](#a-refused-session-goes-on-elsewhere-or-waits), the runner pauses the harness that signs in with it, in every
pool it serves. The pool goes on with its other harnesses, and with every step that runs no agent.

What is paused is the harness as it signs in. Claude Code on a subscription, on an API key its value names, and on
another provider's endpoint are three: each has its own limit, so none pauses another.

Why not the pool: a machine with Claude Code and Codex stopped with the first account to run out, whatever the other had
left. A person's pause and a [configuration error](#a-runner-configuration-error-pauses-its-pool) still stop the whole
pool.

Why one value per harness and not per model: an account's windows are mostly shared by its models. A window of one model
alone, such as Claude's weekly one for Opus, pauses Claude Code whole.

Nothing is configured for it: a workflow falls back when its code lists [several
harnesses](harnesses.md#chosen-from-what-the-machine-has), and one that names a single harness waits for it.

### A paused harness and the run

**A pool is paused for a run** when the pool is, or when one of the run's sessions has no harness left there: each one
the session can use that the pool has is paused. So a run whose sessions can all run on Opus or Astra starts while
Claude Code is paused, and one with a session on Claude Code alone does not. Everything a pool's pause does then holds:
no new task starts there, no slot is granted there, [priority](#strict-priority) goes to the next pool, and it ends at
the earliest time that gives each session a harness.

Why every session and not the first: a run that starts without a harness for its review stops halfway, its PR open.

**Pools come before harnesses.** The run goes to the highest priority pool that fits, and takes there the first harness
of its list that is not paused. It does not go to a lower pool for a harness it prefers. Why: priority says whose
capacity is spent first, and a list already says that each of its harnesses will do.

**A run going on** chooses its harness before each session, and a session whose every harness is paused holds the run,
as a pool's pause does. Its request for a slot carries what that session can use, so a harness only the step's call or
the project's own chooser names is waited for too. A step that runs no agent is not held.

**A session never starts on a paused harness**, but for the runs no pause holds: one a person started during the pause,
and a chat. The first takes a harness that is not paused when its list has one.

**Some runs never fall back**, and wait for their harness:

- a chat's conversation, which stays on the model its person picked. They may start a new chat on another;
- a run kept to one pool, a [comparison's](benchmarks.md#comparisons) or [Run on a
  task's](experiments.md#run-on-a-task), whose sessions each keep to the first of their list that the machine can sign
  in to. Why: a result named after Opus must not come partly from Astra.

A benchmark run that is no comparison's falls back, since it measures what live runs get.

### A runner configuration error pauses its pool

A runner configuration error says a machine of the pool is not set up for the work it was given, which only a person can
fix. `RunnerConfigurationError` is its class in `fact.sdk`. fact raises its subclasses, such as a missing secret or a
credential the provider refuses, and a workflow raises one of its own for anything its steps need from the machine, such
as a deploy key.

It is a project error, never a factory error: the project's admin set the pool up, and fact works as designed.

When a step raises one:

- the step ends, the run is not retried on that pool, it does not count toward the task's failure cap, and the task is
  not held;
- fact pauses the pool with no end, the reason naming the machine and what it lacks; only a person resumes it, the
  project's admin or a factory admin;
- it is a [project problem](project-problems.md), shown in its banner and on Home;
- the run enters a long wait and is granted a slot in the next pool that can take it, by
  [priority](#a-projects-pools-have-priorities).

Why the whole pool, a refused login included, and with no end: a person must act, and going on with another harness
could hide it for weeks. Every pool must be set up right to take runs, and a pool is usually one party's machines. The
pause already exists, and a hold per machine would be new machinery for little gain. A machine of the pool that is set
up right waits with it.

Why not a failure: a missing secret says nothing about the task, and as failures it would fail every ready task until
each reached its failure cap.

The audit log records the pause as the pool's, naming the machine and the step.

### Pool pause, not account usage in the factory

The pause is one value per pool, and one per harness of a pool, written by the party that can see the usage, so another
sender cannot undo it.

Usage reported in heartbeats would not hold: the worker generations of a machine share it, and an older one's report
would reopen a paused harness.

### The usage reserve

The reserve covers every subscription a harness fact ships signs in with: Claude's and Codex's. Each provider has its
own windows and its own reserve, with a field for each window it is known to have:

| Setting | Window | Left to the person by default |
| --- | --- | --- |
| `claude.reserve.five_hour` | Claude's five-hour window | 10% |
| `claude.reserve.weekly` | Claude's weekly windows | 5% |
| `codex.reserve.five_hour` | Codex's five-hour window | 10% |
| `codex.reserve.weekly` | Codex's weekly window | 5% |
| `codex.reserve.monthly` | Codex's 30-day window, the free plan's only one | 5% |

A plan has some of its provider's windows, and the reserve watches those it has.

The two providers share no window names, model or defaults in the code, even where they are equal today. Why: their
plans and limits change independently, and mapping one onto the other hides a window the other does not have.

A window fact does not know has no reserve and pauses its harness only once it is used up. The agent step that saw it
carries a warning naming it and its length, so that it gets a field of its own.

Every runner process on a machine, a draining generation's included, learns its account's windows from the stream of
each agent step it runs, and pauses from them.

With `claude.usage_source: login`, the newest generation's runner also reads the usage endpoint with the machine's own
Claude Code login, at most every 5 minutes. The token agents run with cannot read it, so the person declares that the
login is the same account.

When a window reaches the share left to the person, the runner [pauses that account's
harness](#a-usage-limit-pauses-a-harness-not-the-pool) in every pool it serves, since they share the machine's account.
With a reserve of 10%, a window counts as reached at 90%.

The person sets each reserve with [`fact runner configure`](connecting-a-runner.md#what-configure-asks), and every
runner process on the machine, a draining generation's included, applies a change within seconds, as it does its slots.
A pause already written keeps its end: a person resumes the harness to end it sooner.

The pause lasts until that window's reset plus 90 seconds. The runner neither reads nor writes that account's usage
until then, and goes on watching the other's.

Runners on other machines signed in to the same subscription see the same windows in their own steps and pause the
harness in their own pools, so pools are never linked in configuration.

The `claude.*` and `codex.*` settings are the machine's own, read from its `fact.yaml`, `.env` and variables, never from
the hosted factory.

The reserve is the share left so that runs in progress can finish.

An API key has no window to read, so only a refusal pauses its harness.

### A refused session goes on elsewhere or waits

When the account refuses a session, the runner pauses its harness until the reset, or for an hour when the harness gives
none. This holds for every harness, whatever pays for it: a subscription, an API key or another provider's.

1. The session and its uncommitted work are saved, as when [a limit ends one](runs.md#uncommitted-work).
2. When the session can use another harness of the machine that is not paused, the step goes on there at once, in the
   same workspace. It resumes the session when that harness is the same program, such as Claude Code on an API key.
   Otherwise a new session starts on the step's context, told that the work so far is on the branch.
3. Else the run waits like any run the pause holds. It resumes the same session in another pool that can take it, or in
   the same one after the reset.

Why start over and not wait: a weekly window can be days from its reset, and the commits hold the work. What is lost is
what the agent had read and thought.

A run never goes back to a harness that refused it before that reset, even when the pause could not be written, so it
cannot meet the same refusal in a loop.

It is not a failure: nothing counts toward the failure cap, and no notification is sent. Why: the work is sound and only
the account is short, so failing would throw a session away and could hold the task for a person.

This is the framework's, for every harness that reports a refusal, so no workflow handles usage. The reserve makes a
refusal rare, and with overage credits it does not happen.

## Budgets

A project may set `budget_usd_per_day` in its `.fact/project.yaml`: one amount, over all its pools and harnesses. None
set: no limit.

**It limits money, not usage.** What counts is what its runs' steps were billed per call since 00:00 UTC, dry, scoring
and benchmark runs included: a session on an API key or a provider's, and the model calls of a
[script](../guides/script-steps.md). A session on a subscription counts nothing, though its cost is recorded and shown:
its plan is paid already, and [the usage reserve](#the-usage-reserve) limits it. Why: [The daily budget counts only what
is billed per call](../adr/2027-01-02-the-daily-budget-counts-only-what-is-billed-per-call.md).

Each step records whether its session signed in with a subscription or is billed per call, which the runner knows. A
plan with a flat price that signs in with a key counts as billed per call, since nothing tells them apart.

An [estimated cost](../adr/2026-12-27-a-cost-no-harness-reports-is-estimated-from-a-price-table.md) counts like a
reported one. A step billed per call with no known cost counts nothing, and the project's page says how many there were.

At 80% the project's admins get a warning. At 100% every harness billed per call is paused for this project, in all its
pools, until 00:00 UTC. That is [a paused harness](#a-paused-harness-and-the-run) like any other, so:

- a run that can go on with a subscription does, and the others wait for it or for the next day, whichever comes first;
- a project whose harnesses are all billed per call starts nothing new;
- a restart is held, and a person's start and a chat are not.

A running session finishes, so a day can go over by what it costs. A script is never held, as fact does not know
beforehand that it calls a model.

The factory works the pause out from the day's spend each time it is read, and stores none. Why the factory and not the
runner: it has the cost of every step, while a runner sees its own alone.

While it holds work it is a [project problem](project-problems.md), with one action for an admin: lift it for the rest
of the day.

A budget never fails or stops a run. Work that is held costs nothing and loses nothing.

A party that lends a key limits it at its provider. A session the provider then refuses [pauses that
harness](#a-refused-session-goes-on-elsewhere-or-waits).

## On-demand compute and managed compute

GitHub runners and Daytona start compute per run, with nothing connected while a run waits days for a review. They
cannot host a project's workflows, so such a project also needs a long-lived runner. Serving a project that has only
on-demand compute is not designed.

Compute that fact hosts or pays for, a managed runner or a managed sandbox, serves one project and holds no fact secret.

Inference on managed compute goes through a proxy fact hosts, with a token per run, or through an egress proxy that adds
the key, so the provider's key never enters the sandbox. Each customer's usage is metered and billed to them. The choice
of proxy and the metering are not designed.

Managed pools, the inference proxy and the run token limit are designed together in the [backlog](backlog.md), Managed
inference.

Until billing exists, fact supports self-hosted runners only: compute and keys are the user's own.
