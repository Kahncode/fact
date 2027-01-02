# Run start

What happens between a start and the first step: finding the task, the refusals, the `route` hook, the run row, the
workflow's input and the handoff note. `start_task` (`api/src/fact/api/start_task.py`) is the one way a task's run
starts. It is a sequence of steps: find the task and refuse it, wait for a runner or route it, place its run on a pool
(`start_placement.py`), launch its run (`start_launch.py`: the row, the input, Temporal), settle what the start changes.
They share its options and what routing found (`start_options.py`).

## Who starts a run

The scheduler, Run now (`POST /runs`), Run on a task ([experiments](experiments-and-benchmarks.md#run-on-a-task)), Plan,
a chat, a restart, and the background starts of scorers and benchmarks all go through `start_task`. The scheduler and an
experiment's `analyze` cron call it directly with `scheduled: true`, which is what makes the start the scheduler's and
not a person's.

`POST /runs` is open to the task's project's `member` and `admin`, a factory admin and the service. It takes `task_key`,
and optionally:

- `project`, to name it when several share the issue;
- `override_deps`, to ignore an ancestor not ready and unfinished dependencies;
- `handoff: false`, for a start without the last run's note, as after a forced stop;
- `instructions`, for this run ([instructions](task-holds.md#instructions-for-the-next-run)).
- `restart_of`, a run of the task that fact itself starts again (a lost run, an upgrade's). It makes the start a
  restart, the factory's and not a person's: a pause and the budget hold the run, it [waits for its
  slot](scheduler.md#slots), and it keeps that run's forced variant and the [pool it was kept
  to](scheduler.md#a-run-kept-to-a-pool).

Its policy is `project(write, by_start(project, task_key))`: the project is the body's `project`, else the task's (an
internal key's own project, an issue's full mirror row). A `viewer` gets 403, a person who cannot read that project 404.
The task is then looked for in that project alone, so a task of another project is 404.

A body naming no project the mirror knows of searches every project, which only a factory admin or the service may do:
anyone else gets 404. `override_deps`, `scheduled: true`, `handoff: false` and `restart_of` are the factory's own (the
upgrade's restarts, the scheduler) and Run now never sends them: for anyone else they are 403 (`FACTORY_FIELDS`).

A run records what started it: its trigger (`manual`, `scheduler`, `plan`, `restart`, `score` or `benchmark`) and
`started_by`, a person or the scheduler, which stands for the factory itself: a restart and the background runs are its
own.

## Finding the task

An internal task is found by its mirror row, in the project its key names. An issue is looked up in the task source of
the project given, else of every registered project.

While searching every project, one whose settings or source cannot be read is skipped, and named in the 404 if nothing
is found. An issue in several projects is 409. With the project given, its broken source is 502 and its invalid config
422, but a chat's start skips a workflow settings file that is invalid ([AI edit](fact-chats.md#ai-edit)).

A person's start that names its project first [catches it up](scheduler.md#a-quiet-project) from GitHub when it is
quiet, for at most about 15 seconds. A catch-up that fails is logged and the start goes on.

The task is read afresh from its source, never from the mirror, which may be older than its close or its last edit. A
task's text reaches the run only from this read.

## Refusals

What the task itself refuses is checked before Temporal is needed, so an unknown task or a missing dependency is told
even while Temporal is down. The connection is made on first use, so the API starts without Temporal too.

| Why | Status |
| --- | --- |
| The factory is [halted](runner-pools.md#halting-the-factory) | 409 |
| The project's `fact` range excludes this version, by its config or by what its newest worker generation refused | 409 |
| The task is closed | 409 |
| The issue's text is [not trusted](task-holds.md#only-trusted-text-runs), but for a planning session | 409 |
| An ancestor is not marked ready, unless overridden (`not_ready_ancestor`) | 409 |
| A dependency is not done, unless overridden (`missing_deps`), or a [hidden link](task-mirror.md#hidden-links) stands for one (`missing_deps` cannot name it) | 409 |
| A planning session's task, a gate's chat, a chat on results or a person's task, started as anything but Plan or Chat | 409 |
| A person's Run now on a task held, an idea or not marked ready ([Run now](task-holds.md#run-now)) | 409 |
| `restart_of` names a [dry run](experiments-and-benchmarks.md#dry-runs), as a restart is a live run | 409 |
| Plan, in a project that names no chat workflow (`workflows.chat`) | 422 |
| The task already has a run queued, running or waiting; the answer names it | 409 |
| Temporal is out of reach | 503 |
| Temporal refuses the start | 502 |

### A scheduled start

The scheduler's start is refused (409) for more reasons, so a stale mirror never starts the wrong work:

- its project is paused;
- it is a scheduled task that is not due;
- it carries `fact:needs-human`;
- a [chat is open on it](task-holds.md#a-chat-open-on-a-ready-task);
- it is at the failure cap, unless a person released the streak;
- none of its project's pools can take it: each is paused, at its cap or without a free runner. This is checked before
  `route` is called;
- no pool with the harnesses its workflow needs can take it, known once it is routed. The workflow is then [kept on the
  task](scheduler.md#which-harnesses-a-run-needs).

Otherwise the start picks [its pool](scheduler.md#choosing-the-pool) once the workflow is known, and the run's row and
input name it.

A person's start and a restart ignore these (with no pool that has its harnesses, a person's run starts without a slot
and waits for one, and a chat is refused with a 409), but for what [Run now](task-holds.md#run-now) refuses. A restart
removes `fact:needs-human` from a held task before it starts, the hold its run's stop added
([upgrades](../spec/upgrades.md)); failing to is 502. No other start removes it, and a planning run's start leaves the
task's `task_held` alone too: a chat never releases a hold.

## Choosing the workflow

A chat runs the project's chat workflow (`workflows.chat`), whatever it is about: a task, [a gate or
results](gate-and-results-chats.md), or nothing yet. A task that names its workflow takes it: a scheduled task, a new
project's setup, and an analysis, whose workflow is [built in](builtin-workflows.md). A scheduled task's is always its
project's own, even when it has a built-in one's name. Every other start asks the project's `route` hook. There is no
default and no fallback. Why: [Workflow routing is a project
hook](../adr/2026-12-10-workflow-routing-is-a-project-hook.md).

`route` is a pure function in the project's `.fact/hooks/route.py`. It takes a `TaskInfo`
(`core/src/fact/core/hooks.py`) and answers a workflow class. A project that extends the stock uses the stock's hook
unless it writes its own. Every project must have exactly one, and [the check](workflows.md) calls it over sample tasks.

The task's parent comes from its mirror row, and its trigger is `scheduler`, `manual`, `plan` or `restart` (a lost run,
or one an upgrade stopped, started again).

The hook never runs in the API. `start_task` runs the framework workflow `fact.hook` on the project's workflow queue, in
the project's own namespace, and waits at most 10 seconds (`api/src/fact/api/routing.py`).

The run is pinned to the build id that answered, so routing and running read the same `.fact/`.

### When routing fails

Routing fails when the hook raises, answers something that is not a workflow of the version, or does not answer in time.

| The start | What happens |
| --- | --- |
| Scheduled | no run is made, the task is [held](task-holds.md#routing-holds) with the error, 409 |
| A person's | nothing is held; 409 with the error |
| Scheduled, on a timeout when a worker took the call | nothing is held; 409, and the call is kept: the scheduler's next pass reads its answer |
| A person's, on a timeout when a worker took the call | nothing is held; 502 saying the runner was too slow to answer |
| Either, on a timeout when no worker took the call | nothing is held; 409 saying that no runner is connected, or which connected ones do not run the project and their hold |
| Either, when Temporal refuses the call | nothing is held; 502 |

After a timeout, `route` reads the call's own history in Temporal: with no workflow task ever started, no worker took
it. Why not the heartbeats: a runner can be connected and not run the project. A history that cannot be read counts as a
worker that took it.

Why a late answer holds nothing: the check already called the hook over sample tasks and got a workflow for each, and a
hook is pure, so a late answer is the runner's load. A hold would send a person to fix code that works, and nothing but
a person would release it.

### A kept call

A scheduled start stops waiting after the same 10 seconds, but its call goes on, for 4 minutes in all. The task's mirror
row records it: its workflow id, the build id of the project's version current when it was called, and the time
(`route_call_id`, `route_call_build`, `route_called_at`). The next pass reads that call instead of calling the hook
again (`api/src/fact/api/kept_routes.py`):

| The call | What the pass does |
| --- | --- |
| answered | starts the task, pinned to the build id that answered |
| still runs | puts the task off again |
| failed | holds the task with the error, as a hook that raised |
| was made on another version than the current one | ends it and calls the hook again |
| ended with no answer, or Temporal no longer has it | calls the hook again |

The record is cleared once the call is used, failed or dropped, and when a person's start routes the task. It stays
while Temporal cannot be asked. A call no worker took is ended at once and never recorded.

The preview shows such a task as `waiting for the route answer, since <time>`. It has no hold: it keeps its turn.

Why the whole build id and not the config version alone: a new fact version changes it too, and a run pinned to a
version that is no longer current may find no worker.

Why 4 minutes: the foreman ends every workflow over 5 minutes old that [no run row
holds](task-mirror.md#lost-and-orphan-runs).

### A start in a quiet project

The runners of a [quiet project](scheduler.md#a-quiet-project) do not serve it, so nothing can answer `route`. A
person's start that needs routing is therefore not refused. After the task's own refusals, its run is reserved at once
as `queued`, holding no slot, with what was asked in `runs.waiting_start` and no workflow type
(`fact.api.waiting_starts`). An open run ends the quiet, so the runners pick the project up again at their next config
round.

Until one of them serves it, the project is awake with nothing to answer `route`: after a resume, a first waiting run or
a chat. A person's start waits then too. `projects.left_out_at` says so (`fact.api.quiet.awaits_runner`): set when a
runner is first told to stop serving the project, cleared when a runner makes a version of it current.

`start_next` completes it, under the project's lease and before any slot or new task (`fact.api.start_waiting`): the
task is found and routed again, and the same row is filled and started.

- It is tried right after the start, when a runner makes the project's version current, when a runner's capacity comes
  back, and at each of the foreman's passes.
- While no runner serves the project, or GitHub, Temporal or the runner does not answer, it keeps waiting.
- When Temporal does not take the start of a run already filled, the run waits again and holds no slot. If that start
  had reached Temporal after all, the run goes on as soon as its workflow reports, and a retry finds its workflow
  instead of starting a second one.
- Any other refusal, such as the task closed since, ends the run `failed` with a `run_failed` in the Inbox. It never
  ran, so it counts toward no failure cap.
- Stop ends it `stopped` at once: Temporal has no workflow of it. The reconciliation of closed runs leaves it alone for
  the same reason.
- `created_at` becomes the time it really started, so the reconciliation's grace covers it.

Why a run and not a note on the task: the open run is what wakes the project, and the person sees it and can stop it. A
start that names its workflow (planning, a chat, a scheduled task) needs no routing: it goes to Temporal at once, whose
queue holds it until a runner is back.

## The run row

The run is inserted as `queued` before Temporal is asked, so a workflow of a run always has its row. The row holds its
slot from then on, unless the run [asks for one](scheduler.md#slots) first, and a scheduled task's fire is consumed in
the same commit.

A task has at most one run going of each sort, however its starts race: one work run, and one planning run, its chat's.
Neither refuses the other, so Run now starts a task whose chat is open. The check for an active run of the same sort
(`fact.api.run_start.active_run_id`) is made early, to refuse before routing, and again in the transaction that inserts
the row, under the task's lock (`fact.api.task_start_lock`): a transaction-level advisory lock on Postgres, keyed by the
project and the task, and on SQLite its one write lock. The second of two starts waits for the first to commit, then
answers 409 naming its run; the scheduler goes on to its next candidate.

The lock covers the check and the insert alone, never routing or a call to GitHub or Temporal. A start that never
reaches Temporal finishes its row, which frees the task.

Why a lock and not a unique index: an index is a constraint on an existing table, so a breaking migration, and it would
have to accept the duplicates already stored.

The workflow id is `run-<safe task key>-<n>`, `n` one past the highest ever used for the task, so a number is never
reused. A number the same task's start in another project took at the same moment, or that Temporal already knows, is
skipped for the next, up to 3 tries.

A start that never reaches Temporal keeps its row as finished and `failed`, which keeps its id used. It gives its slot
back, and it does not count as a run for the failure cap or the handoff note. A start that timed out may still have
reached Temporal: its first activity then finds this row and updates it.

## The workflow's input

The workflow starts on `wf-<project>` (`builtin-<project>` for a [built-in workflow](builtin-workflows.md)) with a
`RunInput` (`core/src/fact/core/types.py`). It carries what workflow code cannot read for itself: the task, the
repositories, the project's step defaults and classification rules, the stages of the workflow's file, the runner pool,
the idle time of a session, the run's page link and the experiments' variants.

The repositories come in merge order, each with the task's branch. They are only those the API admitted, never one a
refused version adds on the default branch. A task with a [workspace of its
own](internal-tasks.md#a-workspace-of-its-own) gets that one.

A built-in run is in no experiment, and a benchmark run takes the default of every experiment but the one its comparison
forces. Otherwise each experiment the project declares assigns the run a variant or the default, a variant being
recorded on the row ([experiments](experiments-and-benchmarks.md)). A forced variant overrides its experiment's
assignment and is recorded too: a comparison's variant, Run on a task's pick, or, for a start with `restart_of`, the
variant forced on that run while the project still declares it (`fact.api.forced_starts`). Any other live start is
assigned afresh.

Plan on a task whose last planning session left an uncommitted draft passes that draft and its saved session, so the
planning resumes.

Once Temporal took the run, the pending instructions are marked taken, and the notifications that an earlier run's
failure or hold left are resolved.

A dry run starts from its base SHAs instead, with no handoff note, releases no hold and resolves no notification.

## The handoff note

A run gets the note its task's last work run left, whatever chat ended since, and whatever that run's outcome: what it
did and why it ended. What writes it is in [run lifecycle](run-lifecycle.md).

Only the latest finished run counts, skipping starts that never reached Temporal. An older note is never used, because
it describes an older state of the branch.

There is none when that run left none: writing it failed, or no workflow code ran at its end (a forced stop, or an end
recorded from Temporal).

A scheduled task's run never gets one: each is new work on a fresh branch.
