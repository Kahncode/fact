# Scheduler

How the factory decides what runs next: what calls `start_next`, what one call does, how slots are counted and granted,
which tasks are candidates, and what the preview shows. Why a task waits is in [holds](task-holds.md), why a pool takes
no run in [runner pools](runner-pools.md), and the start itself in [run start](run-start.md).

## Nothing ticks

`start_next(state, project)` (`api/src/fact/api/scheduler.py`) runs when something may have freed a slot or readied a
task. It runs in the API, and in the foreman's process at the end of each project's pass.

The scheduler is not a Temporal workflow. It is stateless and the start checks everything again, so durability would add
nothing, while a workflow ticking with nothing to do would fill Temporal's history.

`start_ready` repeats `start_next` for a project until it neither grants nor starts, which fills all its pools.
`start_all` does that for every registered project.

## Triggers

| Event | Fills |
| --- | --- |
| A run ends: recorded finished, stopped by force, or found closed by the foreman | its project |
| A run gives its slot back or asks for one | its project |
| A hydrate changed what the scheduler reads of a task | its project |
| A person's action on a task was written on GitHub, but its [hydrate failed](task-mirror.md#hydrating-one-task) | its project |
| A batch of the [to-read list](task-mirror.md#the-to-read-list) did (a webhook, or what the foreman found left) | each project whose tasks it changed |
| A heartbeat brought a pool's capacity back from none | that pool's project |
| The first heartbeat on a pool after its pause reached its end | that pool's project |
| The first heartbeat on a pool after the pause of one of its [harnesses](runner-pools.md#a-paused-harness) ended | that pool's project |
| The first heartbeat on a project's pools after 00:00 UTC, which ends a [daily budget](runner-pools.md#daily-budget) hold | that project |
| A scheduled task fires | its project |
| Score past runs, a benchmark's Run, a comparison started, or an Analyze whose runs are scored first | its project |
| A runner makes a version of a project current, and that released routing holds, a [start waits for a runner](run-start.md#a-start-in-a-quiet-project), or its runners had left the project out while it was [quiet](#a-quiet-project) | its project |
| A person's start waits for a runner | its project |
| A project is resumed | that project |
| A person clears a pool's pause, or that of one of its harnesses | that pool's project |
| A factory admin releases the halt | every project |
| A breaking upgrade's tasks started again | every project |
| A foreman's pass ends | the pass's project, and any other whose tasks an issue it read moved |
| `fact scheduler on` (dev) | every project |
| `fact scheduler run-next` | one call for each project |

In the API the call runs after the response, so a worker's activity never waits on GitHub reads. The foreman's pass is
the safety net for anything an event missed.

A hold that ends by itself has no event, so a heartbeat finds it (`api/src/fact/api/routers/runner_heartbeat.py`): the
end falls between the pool's last heartbeat, from any of its connected runners, and this one. For a budget that is a
comparison of times, whether or not the budget held the project; for the pauses it is one read of the pools the
heartbeat names, which its answer uses too, and one of their harnesses' pauses.

Why the last heartbeat of any runner and not of this one: with several machines on a pool, each would call `start_next`
for the same end.

A run's end first holds the task if it reached the [failure cap](task-holds.md#failure-cap), then, after a benchmark
run, moves on the [comparisons](benchmarks.md#comparisons) it counts for, then starts the project's
[analyses](experiments-and-benchmarks.md#analysis) whose runs are all scored, before its slot is filled.

## One call

`start_next` grants or starts at most one thing and says what it did (`NextStart`: started, granted, skipped with
reasons, or why nothing). One start a call lets `run-next` start exactly one task for each project.

1. The factory is halted (hold `halted`), or a breaking upgrade holds it (hold `upgrading`,
   [upgrades](upgrades.md#a-breaking-hosted-deploy)): nothing starts and no slot is granted.
2. Take the project's lease. If another call holds it, ask the holder to run again and return.
3. Complete a [start waiting for a runner](run-start.md#a-start-in-a-quiet-project), if one can start now. Else grant a
   slot to the oldest run asking for one that a pool can take and the project's [daily
   budget](runner-pools.md#daily-budget) does not hold. One that cannot be signaled is skipped for the next.
4. In dev, the scheduler switch is off: no new task.
5. The project is paused: no new task.
6. [No pool takes a run](#choosing-the-pool): no new task, with each pool's reason.
7. Read the candidates from the mirror.
8. When this start is [kept for a background run](#background-runs) and one waits, start it.
9. Else re-read each candidate in turn and start the first still valid, on the pool its start picks.

Runs already going come before new work, so step 3 comes before the switch and the project's pause. A slot asked back
needs what a new task needs: a pool under its cap if it has one, not paused, with a free slot its runners advertise.
While every connected pool is paused, only a run a person started during the pause gets one ([what a pause
holds](runner-pools.md#what-a-pause-holds)). While the daily budget holds the project, only a run a person started once
the budget was reached does. Once the hold ends, the runs it held are granted before any new task.

### A run kept to a pool

A run may be kept to one pool for its whole life (`runs.kept_pool`): a
[comparison](benchmarks.md#comparisons)'s run to its setup's, [Run on a
task](experiments-and-benchmarks.md#run-on-a-task) to the one picked. Its start and every slot it asks back come from
that pool alone (`fact.core.pool_choice.usable`), however long it waits and whatever the others have free.

- That pool's pause holds it whoever started it: it has no other pool to go to, and going past the pause would spend
  what the pause keeps.
- It never falls back to another harness: each of its sessions waits for the first of its list that the pool has, while
  [that one is paused](runner-pools.md#a-paused-harness).
- A person's start on a pool that is paused or has no runner is not refused. The run starts without a slot, as a restart
  does, and asks for one (`fact.api.start_pools.must_wait`), as when that pool lacks [its
  harnesses](#which-harnesses-a-run-needs), even if another has them. A pool only at its cap or without a free slot
  takes it [past the cap](#runs-past-the-cap).
- While that pool is paused, has no runner or is no longer declared, the run shows as
  [paused](runner-pools.md#a-paused-run).
- fact's restart of it keeps the pool while the project declares it, else picks by priority.
- While it waits for a slot, [background runs](#background-runs) and new tasks go on in the other pools.

### Background runs

With no candidate and no run asking for a slot, a background run takes the slot: a scoring run, else a benchmark run, a
comparison's before the open fill's, and in the fill what a person asked for first ([experiments and
benchmarks](experiments-and-benchmarks.md)).

With candidates, every fourth start is kept for one (`fact.api.kept_starts`). `background_turn` reads the triggers of
the project's latest 3 starts and whether a background run goes. The start is kept when all 3 were tasks (trigger
`scheduler`), and `BackgroundTurn.kept_before` (`fact.core.scheduler`) refuses it while:

- a background run goes, however it started;
- a run asks for its slot back, one [kept to a pool](#a-run-kept-to-a-pool) left out;
- the first candidate is `urgent`;
- a due scheduled task that nothing holds waits, whatever its priority (`due_waiting`).

When no background run waits, or its start is refused or fails, the next candidate starts. The turn stays: a background
run that comes later takes the next start.

Only the starts `start_next` makes count, so a person's start, a restart and a start that never reached Temporal move
nothing. The rule is read from the rows each time, so a restart of the API changes nothing.

Why any background run going holds the next one back: nothing records whether a run took a kept start or a free slot,
and one already going has its share of the pool.

`fact.api.background_waiting` finds the run that waits, for the starts and the preview alike.

### Choosing the pool

A project's runs use all its pools. `core/src/fact/core/pool_choice.py` picks the pool, purely, from each pool's load
(`api/src/fact/api/pool_loads.py`); `start_next`, a start and the preview all call it.

- **Only a pool with the run's harnesses is considered**, at every grant ([which harnesses a run
  needs](#which-harnesses-a-run-needs)).
- **Priority is strict.** The highest `priority` that can take the run gets it. A lower pool gets work only while no
  higher one can: each is [paused for the run](runner-pools.md#a-paused-harness) (`pause_for`), at its
  `max_concurrent_runs`, or without a free advertised slot.
- **Equal priorities are one tier.** Within it, the pool with the fewest runs holding a slot comes first, then the one
  given a run the longest ago (`pool_grants`, one row per pool, written at each start and grant).
- **The pool is chosen at every grant**: at a run's start, and each time it gets a slot back after a long wait. A [run
  kept to a pool](#a-run-kept-to-a-pool) is offered that one alone. A run holding a workspace never changes pool, and
  nothing is stopped to free a better one.
- **A built-in workflow's run never takes a `github` pool**, whose job loads the project's own version alone.

When no pool has the harnesses, the hold is `harness` and its reason names what is missing: "No runner pool has Claude
Code". It pauses no pool. When a pool has them and none takes the run, the reason lists each such pool's, in priority
order. The hold is `cap` if any pool is at its cap, else `runners` if any lacks a free runner, else `pool_paused`. A
pause is named only when every pool is paused, since otherwise the others' cap or runners are what a person can act on.

#### Which harnesses a run needs

A runner reports what each workflow and scorer of a version needs (`worker/src/fact/worker/version_needs.py`), read from
its code: for each distinct agent session, the harnesses it can use (`fact.core.harness_needs.WorkflowNeeds`). That is
the one it names, or any of a `first_usable` list. A chooser function of the project's own states nothing, so it filters
nothing; the workflow's other sessions still do.

It goes to `PUT /runner/projects/{project}/version-needs`: before a new config version is served, as a new generation
makes the versions it started with current, and before fact's built-in workflows are. The API keeps a row per version
(`version_needs`), since a run stays on its own version. A run with none yet, or whose version was not reported, takes
the newest reported one's; a workflow nobody reported goes to any pool.

A pool has a harness when every machine connected to it can sign in to it, with a subscription or an API key alike
(`harness_sign_ins` in the heartbeat). A harness pointed at another endpoint, or a project's own program, is judged by
the secrets its `env` names: the heartbeat lists those the machine lacks (`secrets_missing`). One that names none states
nothing. A `github` pool, and one with no machine connected, is never filtered.

A run is routed before its pool is picked (`api/src/fact/api/start_placement.py`), as its workflow says what it needs.
When no pool fits:

- **A scheduled start**, and a scoring or benchmark run's, is refused. The workflow `route` chose is kept on the task
  (`tasks.routed_workflow`, `routed_build`, `routed_at`), so the queue and the task say what is missing, and later
  passes skip it without routing it again until the task or the project's version changes.
- **A person's start** is made, holding no slot, and asks for one as a restart does.
- **A slot asked back** waits, a chat's too.
- **A chat's start** is refused with the missing harness ([choices](interactive-sessions.md#choices)).

A heartbeat whose sign-ins or missing secrets changed, and a runner that stops, fill the project's pools at once.

The run's row records its pool (`runs.pool`), and each step the pool and machine it ran on (`steps.pool`,
`steps.machine_id`), as a run may use several.

### The lease

Calls for one project are serialized across the API and the foreman's process, so they never start past a cap, whichever
pools they pick. A call that finds the lease held marks it and returns at once; the holder runs once more before it lets
go, so no event is lost.

On SQLite the lease is a row in `pool_locks` (its `pool` column holds the project), renewed before each re-read and
start, and it expires after 5 minutes if its holder died. A transaction lock would not do: SQLite has no row locks, and
holding its write lock over GitHub and Temporal calls would block the start's own writes.

A holder that outran its lease stops and leaves the start to the new holder.

On Postgres it is a transaction-level advisory lock keyed by the project, held by one open session, so a dead holder's
lock goes with its connection. The holder looks for waiting calls again after it commits, so one landing as it lets go
is served.

## Candidates

A project's candidates are its first 10 tasks that nothing holds, read from the mirror alone
(`api/src/fact/api/candidates.py`).

The mirror is read narrowly (`api/src/fact/api/mirror/reads.py`). `start_next` reads its project's candidates a page of
20 at a time, in start order, with a `LIMIT` (`candidate_rows`). SQL leaves out what holds a task by itself: not ready,
not trusted, `fact:needs-human`, a dependency not done, a work run in progress (a chat's is none). The rest is decided
in Python on the page: an internal task's own rules, an ancestor not ready (its ancestors are read a generation at a
time), the failure cap and a [chat open on it](task-holds.md#a-chat-open-on-a-ready-task) (the runs of the page's tasks
alone), and a known [harness](#which-harnesses-a-run-needs) no pool that takes a run now has. It stops once it has 10,
or after 10 pages: a project whose first 200 such rows are all held that way offers nothing this time and logs
`candidates_scan_capped`. The scheduler need not be perfect, but a pass must cost the same however many tasks are ready.
A project its pause, budget or `fact` range holds is not read at all.

The preview reads each project's first 50 ready tasks (`PREVIEWED`, `previewed_rows`), held ones included, with their
ancestors and runs, decides their holds the same way, and counts the project's others (`offered_counts`). The [task
lists](task-lists.md) read a page.

Why: reading every row of the mirror and every run, on each `start_next`, each preview and each Tasks page view, grew
with every closed task of every project. On the hosted factory it was most of the database's egress.

A row's `body` is most of its bytes and is deferred on the model: a query that uses it asks for it (`undefer`;
`store.find` does), and any other read of it raises. The recomputes (`mirror/derived.py`) read their rows without
bodies.

Why: with bodies loaded, the mirror's recomputes were most of the hosted database's egress.

A task is offered when it is ready and has no work run in progress. Ready means one of these:

- an open `fact:ready` issue, even one still labelled `fact:idea`, whose text is
  [trusted](task-holds.md#only-trusted-text-runs);
- a scheduled task that is due;
- an open task fact created, but for those that [never queue](internal-tasks.md#tasks-that-never-queue).

A ready parent without a work type is not offered; the task sync closes it.

### Order

Tasks are ordered by priority, then a due scheduled task before any other, then by issue number, then by id. Other
internal tasks come after every issue of the same priority. The priority is the task's own: one an urgent task waits on
starts in its own turn ([why](../spec/scheduling.md#order)).

In SQL the issue number is the key's length, then its text (`start_order_sql`): the same order within a repository.
Across a project's repositories the pages are close to start order, and the candidates read are put in start order
again.

### Reading again before a start

The mirror may be stale, so it only proposes. An issue is hydrated and checked in the mirror once more, then the start
reads the task from its source. An internal task's row is its truth, so only the start reads it.

A candidate that changed, or that the start refuses, is skipped and the next one is tried.

## Slots

A slot covers compute, not the whole run. A pool's `max_concurrent_runs` counts the runs that hold one in it
(`runs.holds_slot`, `runs.pool`), on every machine of the pool. It is the only concurrency cap, and optional: without
it, only the free slots the pool's runners advertise limit it. A `github` pool, whose runners advertise none, does not
load without one.

1. A run holds a slot from its start, but for a restart (below) or a person's start no pool has the harnesses for.
2. Before a long wait (a gate, a question, a review) the run gives it back, and another task may start.
3. Its next work that needs compute asks for one: `runs.wants_slot_at` is set. The request may name the harnesses the
   next session can use (`runs.slot_harnesses`, kept until the grant), which count beside its workflow's needs.
4. `start_next` picks a pool and grants it with the `slot_granted` signal, which names that pool (`GrantedPool`).
5. The run's end frees it.

The run's next `prepare_workspace` goes to the granted pool's queue (`sdk/src/fact/sdk/slots.py`). It prepares from the
pushed branch and the artifact store, so any pool can go on with it. A run moving off a `github` pool ends its job there
first.

The run asks at the first compute after a wait, not when the wait ends. An approval that only merges, or a rejected gate
that ends the run, therefore never asks. Waiting for CI is not a long wait and keeps the slot. What happens to the
workspace in a long wait is in [run lifecycle](run-lifecycle.md).

The signal goes before the row. A lost row write only repeats a grant, which the workflow ignores when it is not asking;
a lost signal would leave a slot held by a run still waiting. The row is marked only if it still holds the request the
signal answered: a run that withdrew it and asked again meanwhile keeps its new request, granted next.

The request is on the run's row and the grant in the workflow's history, so a worker restart loses neither. Giving back
and asking are idempotent.

Each of the foreman's passes frees the slot of an ended run that still holds or asks for one, and [records the runs
Temporal already closed](task-mirror.md#runs-that-ended-without-saying-so).

A restart (an upgrade's, a lost run's) is the factory's start, and is made whatever the pools' state. Its start
therefore takes no slot: the row is written with `wants_slot_at` set, and `start_next` grants it as any slot asked for.
The workflow is told so (`RunInput.starts_without_slot`) and waits for the grant at its first compute, before a GitHub
runner's job is dispatched. Only the [halt](runner-pools.md#halting-the-factory) refuses the start.

Why the start asks, and not the workflow: the pools fill right after an upgrade's restarts, and new tasks would take the
slots before the workflows had asked. A grant that lands before the workflow asks is remembered by the workflow, as its
request may read the row before the grant is written there.

A project version built on an older fact ignores the field: its run goes on without waiting for the grant, though a
pause or the budget still holds it at its next runner step.

### Runs past the cap

A person's start never waits for a cap, a pause or a free slot, only for a pool with [its
harnesses](#which-harnesses-a-run-needs), or for the one it is [kept to](#a-run-kept-to-a-pool) while that is paused or
has no runner. Of the pools with them, it takes the highest priority one with a runner connected that is not paused,
else the highest with one connected, else the highest (`pick_past_cap`). A restart is not one. A run with a light
workspace, such as a chat, has a person waiting on it: after a wait it gets a slot at once, on a pool picked the same
way, as its start did. After a [runner configuration error](runner-pools.md#runner-configuration-errors) it asks for a
slot as any run does, which a paused pool never gives it, unless it is a chat, which never waits for one.

A chat prepared while its person typed keeps the pool its workspace is on, while that pool has its harness, is connected
and is not paused.

Such a run still counts against its pool's cap, if it has one, so new tasks skip that pool until it is back under it. It
also [uses one of the free slots](runner-pools.md#capacity) the runners advertise, when there is one, so a pool without
a cap gives that slot to no new task; a prepared chat's start is the exception.

## Pausing a project

`POST /projects/{project}/pause` and `/resume` set `projects.paused`. What else stops with it, and what a resume starts,
is in [projects](projects.md#pausing-a-project). The scheduler holds every ready task of a paused project, so the tasks
stay visible with their reason instead of vanishing. Runs already going continue, and Run now still starts one.

The start refuses a paused project's scheduled start too, for a call that raced the pause.

### A quiet project

A paused project with no run open is quiet (`fact.api.quiet`). `is_quiet` reads those two facts in a query each time;
nothing stores it. A chat counts by its planning run, so the draft a chat leaves once its run ended keeps no project
awake. `GET /projects/{project}` says `quiet`.

| What | While quiet |
| --- | --- |
| Foreman | no pass is due for the project ([task mirror](task-mirror.md#quiet-projects)); its Inbox items stay as they are, and only the problems of its runners left open are [resolved](project-problems.md#stored-as-notifications) as it falls quiet |
| Webhooks | a delivery about a repository only quiet projects use is answered and dropped ([GitHub](github.md#webhooks)) |
| Runners | `GET /runner/projects` leaves it out from 15 minutes after its last run ended, so its runners drop it at their next config round ([runner credentials](runner-access.md)) |
| Problems | no `no_runner`, no `sign_ins_differ`, and no `runner_problem` from a runner's own hold |
| Roles | the signed-in person's are read again as they open the UI ([auth](auth.md#where-roles-come-from)) |

It is caught up from GitHub (`fact.api.sync.catch_up`) when a person who may write to it opens it (`POST
/projects/{project}/catch-up`, which the UI calls) and before a start by hand: one sync pass, at most once every 5
minutes, which holds the project like any other and leaves it due for when it wakes. The claim is one `UPDATE` of
`projects.caught_up_at`, so two API processes never catch it up twice.

Why 15 minutes: a run is recorded as ended before its workflow reports the end to the task, notifies and tears the
workspace down. Dropping the project stops the workers that do it.

When a runner serves a project again that was left out, its ready tasks are offered to the scheduler at once.

Run now in one [waits for a runner](run-start.md#a-start-in-a-quiet-project).

## The dev switch

In a dev environment, `fact scheduler off` stops new tasks and `on` fills every project's pools. The switch is a row in
the database, on when never set, so an API restart keeps it. Outside dev there is no switch and the two routes are not
mounted (404).

`fact scheduler run-next` ignores the switch and nothing else, in every environment.

## Preview

`fact scheduler status` (`GET /scheduler/preview`) shows what `start_next` would do, from the mirror and the heartbeats
alone. It never calls GitHub.

- For each pool: its priority, cap, active runs, slots held, pause, connected runners and why they take no new run.
- The runs asking for a slot, oldest first, each with the pool it would get, or what holds it.
- The first 50 ready tasks of each project in start order, held ones included, with the pool it would get, or what holds
  it. One whose [`route` call](run-start.md#a-kept-call) has not been read yet says it waits for that answer.
- The background run each project's next kept start goes to (`background`), with the task it goes before.
- How many more ready tasks each project has (`more_ready`).

The pools are given out in turn (`core/src/fact/core/start_queue.py`): each planned run takes a slot of its pool before
the next is planned, so the preview shows the spill to lower pools.

The kept start is decided by the same `BackgroundTurn` as `start_next`. The preview shows at most one for each project,
as no second one goes before a task while the first does. It looks for the waiting background run only where the turn
comes among the tasks read, and not at all for the user home and the Projects page, which only count tasks. The UI's
queue lists tasks alone; the slot a background run takes shows there as one fewer.

The code is `api/src/fact/api/scheduler_preview.py`. The Tasks page, Home and the Projects page read the same preview,
so no page computes the queue again. A project's next up count (`project_activity.py`) adds the startable tasks past the
50, counted in SQL, unless something holds the whole project. The preview does not show the factory's halt; the UI shows
that in a banner.
