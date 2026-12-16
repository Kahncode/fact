# Runner pools

A runner pool as the factory sees it: its cap, the capacity its runners advertise, what pauses it, how a Claude account's usage pauses it, and the halt that stops everything. The machines behind it are in [workers](workers.md) and [runners](runners.md), their tokens in [runner credentials](runner-access.md).

## Pools

A pool belongs to one project and is keyed `<project>/<pool>` everywhere, so no pool serves two projects. A project declares any number under `pools` in its `.fact/project.yaml` and runs on the one its `runner_pool` names. A project that declares none has one, `local`.

The factory settings hold only the factory project's own pools, which serve `_factory` alone.

A project's pool gives its name and `max_concurrent_runs` (2 by default). A pool served by GitHub runners says `type: github` with its workflow. How a machine runs a pool, `docker` or `local`, is that runner's own setting, never the project's.

The API reads `.fact/project.yaml` from the project's checkout, else from its home on GitHub, at most every 30 seconds. While it cannot be read, the project stays on the pools it last declared, with its active runs counted there and its tasks held.

A project's admin reads its pools at `GET /pools/{project}`, a factory admin every pool at `GET /pools`. Each shows the cap, slots held, pause, every runner with a token (connected or not) and the tokens no runner has used.

## Capacity

A new task starts only while a connected runner of its pool has a free slot. The pool's cap applies as well ([slots](scheduler.md#slots)).

Every 30 seconds a runner sends `PUT /runner/heartbeat`. For each pool it serves, it says how it runs it, its slots and the free ones, the runs holding them, its fact version, and the names of the secrets it lacks, never a value. It says nothing about usage.

A runner whose Docker is down advertises no free slot on a `docker` pool, with the reason as its hold. A runner unseen for 2 minutes is gone.

A machine's first heartbeat on a pool, or its first after being gone, tells the open pages through `/stream`, so they show the runner connect. In an onboarding project, it also answers the gate waiting for a runner.

Each start takes one slot from the runner with the most free ones, until that runner's next heartbeat says again. Two starts in a row therefore never go past what a runner offered.

A heartbeat fills the pool only when its capacity comes back from none. One that offers a slot a granted run has not claimed yet would otherwise start another run.

A heartbeat between a start and the moment its workspace is prepared may offer that slot again. One run too many can then start; it waits in Temporal for the runner's slot.

A run asking for its slot back answers to the cap alone, never to the advertised slots.

A `github` pool has no runner waiting for work: each run dispatches its own job ([GitHub runners](github-runners.md)). Its cap holds it, and so does having no long-lived runner connected on any of the project's pools, since the project's workflows run on those. The factory's own pools are exempt from the second rule: its workflows run in the control worker.

## Pool pause

A pause stops the scheduler from starting new tasks in one pool, and nothing else. Runs going on finish, runs asking for a slot get it, and a person's start works.

`pool_pauses` holds one row per pool: until when, the reason, who set it and when. The pause is checked before the runners' capacity and before any candidate, so the preview and `start_next` give the real reason.

### Who pauses

| | A runner of the pool | A person (an admin of the project, or a factory admin) |
| --- | --- | --- |
| `PUT /pools/{project}/{pool}/pause` | until a time, which is required | with no end; a time is refused (422) |
| Over a pause already there | only moves the end later | replaces it |
| `DELETE`, to resume | never | yes, a runner's pause too, then fills the pool |

A runner only moves the end later so that a stale one cannot reopen a pool. A draining older version, or a runner whose window already reset, would otherwise shorten the pause. A call that changes nothing answers `changed: false`. No runner shortens a person's pause.

A member gets 403, someone who cannot read the project 404, and an unknown pool is 404. A person's pause and a resume are in the audit log.

A pause that ends is noticed by the next event that fills the pool, at the latest the next task sync pass.

A pause without end is stored as a flag, `no_end`, beside a time in the year 9999, and shown as `paused_until: null`. Making the time nullable would be a breaking migration, and the far time keeps an older worker generation seeing the pool paused.

## Usage watch

A runner pauses its own pools when its Claude account nears a limit, so part of the subscription is left to the person (`worker/src/fact/worker/usage_watch.py`).

The factory stores no usage window and never reads, stores or hands out a Claude credential. Usage limits belong to the account on the runner's machine, which the API may never see. Why: [Secrets come from the runner, fact stores none](../adr/2026-12-03-secrets-come-from-the-runner-fact-stores-none.md).

### The reserve

A window is full when its use reaches 1 minus its reserve, or when the account is already refused. `claude.reserve.five_hour` is 0.10 and `claude.reserve.weekly` 0.05, so the watch acts at 90% of the five-hour window and 95% of each weekly one.

The runner then pauses every pool it serves until the last full window resets, plus 90 seconds. The reason names each full window and its use. It neither reads nor writes until that time, then forgets what it had seen.

A pause that could not be written to every pool is written again each round.

Runs going on finish inside the reserve. Nothing in a run waits for a reset: a step the account refuses is a failed step.

### Where the windows come from

- **From each agent step's stream**, always. Every runner process does this, a draining version's included, since older versions run much of the agent work while they drain.
- **From the usage endpoint**, with `claude.usage_source: login` (the default is `stream`). Only the newest version's process reads it, at most every 5 minutes, with the machine's own Claude Code login.

`CLAUDE_CODE_OAUTH_TOKEN` cannot read the endpoint, so it is never used there. A refused read waits for `Retry-After` but at least 5 minutes, else a wait doubled at each refusal, up to 1 hour.

With `stream`, a restarted runner knows nothing until its next agent step.

With `ANTHROPIC_API_KEY` set there is no subscription to watch, and the watch does nothing.

Runners that share a subscription each see its windows in their own steps, and each pauses its own pools.

These settings, and `worker.keep_awake`, are read on the runner's machine, never from the hosted factory's settings.

## Halting the factory

The kill switch stops everything new. A factory admin sets it with a reason at `/admin/kill-switch`, or with `PUT /admin/halt` when the UI is down. `GET` reads it and `DELETE` releases it; each change is audited.

While it holds:

- `start_next` starts no task and grants no slot;
- every start is refused (409, naming the halt and its time), a person's, a restart's, a planning session's and a background run's included;
- a scheduled task's fire still marks it due;
- runs going on are not touched.

Releasing it fills every pool. Halting twice keeps the first halt's time, author and reason. It is one database row, so it survives a restart, and every signed-in person sees it in a banner.

`POST /admin/runs/stop` stops every open run as Stop does one, with the reason in its handoff note. It answers which runs took the stop and which Temporal refused. It halts nothing, so halt first.

## Keep awake

On Windows, a runner keeps its machine awake while a run of its pools' projects is queued, running or waiting (`worker.keep_awake`, on by default). Elsewhere it does nothing.

It asks `GET /runner/active-runs` every 60 seconds and holds `SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)` while the count is above zero. An API out of reach keeps the state as it was, and stopping the runner releases it.

It counts the projects' runs and not the workspaces this machine holds, which would let it sleep while a run of its pool is still queued.

Windows ties the hold to the thread that asked for it. The watch therefore runs on the worker's event-loop thread, never through `asyncio.to_thread` or an executor.
