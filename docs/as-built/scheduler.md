# Scheduler

How the factory decides what runs next: what calls `start_next`, what one call does, how slots are counted and granted, which tasks are candidates, and what the preview shows. Why a task waits is in [holds](task-holds.md), why a pool waits in [runner pools](runner-pools.md), and the start itself in [run start](run-start.md).

## Nothing ticks

`start_next(state, pool)` (`api/src/fact/api/scheduler.py`) runs when something may have freed a slot or readied a task. It runs in the API, and in the task sync's process at the end of each pass.

The scheduler is not a Temporal workflow. It is stateless and the start checks everything again, so durability would add nothing, while a workflow ticking with nothing to do would fill Temporal's history. The worker deletes a leftover `fact-scheduler` Schedule at its start.

`start_ready` repeats `start_next` until it neither grants nor starts. `start_all` does that for every pool. `start_project_pool` finds a project's pool and fills it.

## Triggers

| Event | Fills |
| --- | --- |
| A run ends: recorded finished, stopped by force, or found closed by the task sync | its project's pool |
| A run gives its slot back or asks for one | its project's pool |
| A hydrate changed what the scheduler reads of a task | its project's pool |
| A heartbeat brought a pool's capacity back from none | that pool |
| A scheduled task fires | its project's pool |
| A new config version released routing holds | its project's pool |
| A project is resumed | its pool |
| A person clears a pool's pause | that pool |
| A factory admin releases the halt | every pool |
| A breaking upgrade's tasks started again | every pool |
| A task sync pass ends | every pool |
| `fact scheduler on` (dev) | every pool |
| `fact scheduler run-next` | one call for each pool |

In the API the call runs after the response, so a worker's activity never waits on GitHub reads. The sync pass is the safety net for anything an event missed, and for anything time-based.

A run's end first holds the task if it reached the [failure cap](task-holds.md#failure-cap).

## One call

`start_next` grants or starts at most one thing and says what it did (`NextStart`: started, granted, skipped with reasons, or why nothing). One start a call lets `run-next` start exactly one task for each pool.

1. The factory is halted (hold `halted`), or a breaking upgrade holds it (hold `upgrading`, [upgrades](upgrades.md#a-breaking-hosted-deploy)): nothing starts and no slot is granted.
2. Take the pool's lease. If another call holds it, ask the holder to run again and return.
3. The pool is at its cap: nothing.
4. Grant a slot to the oldest run asking for one that no hold holds: the pool's pause, or its project's [daily budget](runner-pools.md#daily-budget). One that cannot be signaled is skipped for the next.
5. In dev, the scheduler switch is off: no new task.
6. The pool's project is paused: no new task.
7. The pool is paused: no new task, hold `pool_paused`.
8. No runner capacity: no new task.
9. Read the candidates from the mirror.
10. Re-read each in turn and start the first still valid.

Runs already going come before new work, so step 4 comes before every switch and capacity check, and answers to the cap, the pool's pause and the budget alone, but for a restart, which also needs a free slot its runners advertise. While the pool is paused it grants only a run a person started during the pause ([what a pause holds](runner-pools.md#what-a-pause-holds)), and while its project's daily budget holds it, only a run a person started once the budget was reached ([daily budget](runner-pools.md#daily-budget)). Once the hold ends, the runs it held are granted before any new task.

With no candidate and no run asking for a slot, a background run takes the slot: a scoring run, else a benchmark run ([experiments and benchmarks](experiments-and-benchmarks.md)). Background runs therefore never delay real work.

### The lease

Calls for one pool are serialized across the API and the sync process, so they never start past the cap. A call that finds the lease held marks it and returns at once; the holder runs once more before it lets go, so no event is lost.

On SQLite the lease is a row in `pool_locks`, renewed before each re-read and start, and it expires after 5 minutes if its holder died. A transaction lock would not do: SQLite has no row locks, and holding its write lock over GitHub and Temporal calls would block the start's own writes.

A holder that outran its lease stops and leaves the start to the new holder.

On Postgres it is a transaction-level advisory lock keyed by the pool, held by one open session, so a dead holder's lock goes with its connection. The holder looks for waiting calls again after it commits, so one landing as it lets go is served.

## Candidates

A pool's candidates are the first 10 tasks of its project that nothing holds, read from the mirror alone (`api/src/fact/api/candidates.py`).

The mirror is read narrowly (`api/src/fact/api/mirror/reads.py`). `start_next` reads its project's candidates a page of 20 at a time, in start order, with a `LIMIT` (`candidate_rows`). SQL leaves out what holds a task by itself: not ready, not trusted, `fact:needs-human`, a dependency not done, a run in progress. The rest is decided in Python on the page: an internal task's own rules, an ancestor not ready (its ancestors are read a generation at a time), the failure cap and a [chat open on it](task-holds.md#a-chat-open-on-a-ready-task) (the runs of the page's tasks alone). It stops once it has 10, or after 10 pages: a project whose first 200 such rows are all held that way offers nothing this time and logs `candidates_scan_capped`. The scheduler need not be perfect, but a pass must cost the same however many tasks are ready. A project its pause, budget or `fact` range holds is not read at all.

The preview and the Tasks page still read every ready task of their projects (`ready_rows`), with their ancestors and runs; the Tasks page reads only the project's rows in the states it lists, with the rows they reference.

Why: reading every row of the mirror and every run, on each `start_next`, each preview and each Tasks page view, grew with every closed task of every project. On the hosted factory it was most of the database's egress.

A row's `body` is most of its bytes and is deferred on the model: a query that uses it asks for it (`undefer`; `store.find` does), and any other read of it raises. The recomputes (`mirror/derived.py`) read their rows without bodies.

Why: with bodies loaded, the mirror's recomputes were most of the hosted database's egress.

A task is offered when it is ready and has no run in progress. Ready means one of these:

- an open `fact:ready` issue, not an idea, whose text is [trusted](task-holds.md#only-trusted-text-runs);
- a scheduled task that is due;
- an open task fact created, but for those that [never queue](internal-tasks.md#tasks-that-never-queue).

A ready parent without a work type is not offered; the task sync closes it.

### Order

Tasks are ordered by effective priority, then by issue number, then by id. Internal tasks come after every issue of the same priority.

In SQL the issue number is the key's length, then its text (`start_order_sql`): the same order within a repository. Across a project's repositories the pages are close to start order, and the candidates read are put in start order again.

### Reading again before a start

The mirror may be stale, so it only proposes. An issue is hydrated and checked in the mirror once more, then the start reads the task from its source. An internal task's row is its truth, so only the start reads it.

A candidate that changed, or that the start refuses, is skipped and the next one is tried.

## Slots

A slot covers compute, not the whole run. A pool's `max_concurrent_runs` counts its project's runs that hold one (`runs.holds_slot`), on every machine of the pool. It is the only concurrency cap.

1. A run holds a slot from its start, but for a restart (below).
2. Before a long wait (a gate, a question, a review) the run gives it back, and another task may start.
3. Its next work that needs compute asks for one: `runs.wants_slot_at` is set.
4. `start_next` grants it with the `slot_granted` signal.
5. The run's end frees it.

The run asks at the first compute after a wait, not when the wait ends. An approval that only merges, or a rejected gate that ends the run, therefore never asks. Waiting for CI is not a long wait and keeps the slot. What happens to the workspace in a long wait is in [run lifecycle](run-lifecycle.md).

The signal goes before the row. A lost row write only repeats a grant, which the workflow ignores when it is not asking; a lost signal would leave a slot held by a run still waiting. The row is marked only if it still holds the request the signal answered: a run that withdrew it and asked again meanwhile keeps its new request, granted next.

The request is on the run's row and the grant in the workflow's history, so a worker restart loses neither. Giving back and asking are idempotent.

Each sync pass frees the slot of an ended run that still holds or asks for one, and [records the runs Temporal already closed](task-mirror.md#runs-that-ended-without-saying-so).

A restart (an upgrade's, a lost run's) is the factory's start, and is made whatever the pool's state. Its start therefore takes no slot: the row is written with `wants_slot_at` set, and `start_next` grants it under the cap, the capacity, the pause and the budget. The workflow is told so (`RunInput.starts_without_slot`) and waits for the grant at its first compute, before a GitHub runner's job is dispatched. Only the [halt](runner-pools.md#halting-the-factory) refuses the start.

Why the start asks, and not the workflow: the pools fill right after an upgrade's restarts, and new tasks would take the slots before the workflows had asked. A grant that lands before the workflow asks is remembered by the workflow, as its request may read the row before the grant is written there.

A project version built on an older fact ignores the field: its run goes on without waiting for the grant, though a pause or the budget still holds it at its next runner step.

### Runs past the cap

A person's start never waits for the cap, the pool's pause or its capacity. A restart is not one. A run with a light workspace, such as planning and AI edit, has a person waiting on it: after a wait it gets a slot at once, past the cap and any pause, as its start did. After a [runner configuration error](runner-pools.md#runner-configuration-errors) it waits for the pool to be resumed, unless it is a chat, which never waits for one.

Such a run still counts against the cap, so new tasks wait until the pool is back under it.

## Pausing a project

`POST /projects/{project}/pause` and `/resume` set `projects.paused`. The scheduler holds every ready task of a paused project, so the tasks stay visible with their reason instead of vanishing. Runs already going continue, and Run now still starts one.

The start refuses a paused project's scheduled start too, for a call that raced the pause.

## The dev switch

In a dev environment, `fact scheduler off` stops new tasks and `on` fills every pool. The switch is a row in the database, on when never set, so an API restart keeps it. Outside dev there is no switch and the two routes are not mounted (404).

`fact scheduler run-next` ignores the switch and nothing else, in every environment.

## Preview

`fact scheduler status` (`GET /scheduler/preview`) shows what `start_next` would do, from the mirror and the heartbeats alone. It never calls GitHub.

- For each pool: its cap, active runs, slots held, pause, connected runners and why they take no new run.
- The runs asking for a slot, oldest first, each marked `cap` when the pool has none free.
- Every ready task in start order, with what holds it.

The Tasks page, Home and the Projects page read the same preview, so no page computes the queue again. The preview does not show the factory's halt; the UI shows that in a banner.
