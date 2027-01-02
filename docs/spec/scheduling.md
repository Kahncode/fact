# Scheduling

How fact decides which task runs next: which tasks may start, in what order, what holds one back, and how many run at
once. What a run does once started is in [Runs](runs.md).

The scheduler is not a switch people use: the factory's point is that it runs. A project can be
[paused](#pausing-a-project), which stops fact starting runs of that project by itself.

In development, `fact scheduler on|off` is a convenience for the person at the machine, kept in the database so a
restart keeps it. Off starts nothing new, while runs already going still get their slots back. `fact scheduler run-next`
starts the next work once, ignoring only the switch.

## Pausing a project

A paused project is one fact starts nothing in by itself. It is the only such state: there is no deeper "frozen" one.

- Runs already going carry on to their end, and one lost to a crash or an upgrade is still restarted.
- A person can still start work by hand. Pausing is how someone stops new work piling up while they get the stuck tasks
  finished.
- Nothing starts automatically: no ready task, no scoring, benchmark or analysis. Scheduled tasks' Temporal Schedules
  are paused, and a task that missed fires runs once on resume.

A paused project is **quiet** while it has no run or chat open. Quiet is worked out from those two facts, never switched
on by anyone.

- While anything is open, webhooks, the sync and the runners work for the whole project, so other tasks stay current
  too.
- Once quiet, the sync and the sweeps skip it, its runners stop serving it and its webhooks are dropped. Its Settings
  show those runners as idle, not disconnected, and no problem says that none is connected. A dropped webhook costs no
  database work: a busy repository on GitHub must not load fact.
- Each API process keeps the list of quiet repositories in memory and reads it again at most once a minute, so a
  delivery costs no query however busy GitHub is. A repository is dropped only if every project using it is quiet. A
  project that wakes may miss deliveries for up to that minute, which its runs' own checks and the next sync make up.
- Opening a quiet project catches it up from GitHub, at most once every few minutes, and its pages then work as usual.
  Only a person with write access triggers this: anyone else, a public visitor among them, sees the project as it was,
  so a stranger cannot make fact call GitHub. A start by hand catches up first.
- A run waiting weeks for a review keeps its project from being quiet. The paused banner says how many runs are still
  open, so they can be finished or stopped.

## Starting work

Nothing ticks. Work starts when capacity or a task becomes available, through one function in the API,
`start_next(project)`, for one project at a time, over all its pools:

1. It gives a free slot to the project's oldest run asking for one, in the highest priority pool that can take it ([pool
   priorities](runner-pools.md#a-projects-pools-have-priorities)).
2. It queries the [task mirror](task-mirror.md) for the project's top 10 candidates, in [order](#order), each to start
   in the highest priority pool that can take it.
3. It re-reads each candidate from its source in turn, writes what it learned to the mirror, and starts the first one
   still valid.

A candidate is a ready task: an issue labeled `fact:ready` without `fact:needs-human`, or a [due scheduled
task](scheduled-tasks.md) not held. Every ancestor is ready, every dependency is done, no work run of it is in progress,
no [chat is open on it](planning-sessions.md#the-scheduler-leaves-the-task-alone), and it has not reached the failure
cap.

Every start, by `start_next` or by hand, re-reads its task and is refused once the task is closed. A stale mirror never
starts wrong work.

`start_next` runs on events:

- a mirror change: a webhook, a sync pass or a write-back;
- a run ending, releasing its slot or asking for one;
- a pool's capacity coming back: a runner's heartbeat advertising free slots again, or a person clearing its pause or a
  harness's;
- a pause, of a pool or of one of its harnesses, or a project's daily budget hold [ending by
  itself](#a-hold-that-ends-by-itself);
- a person's action.

Each project's [pass](task-mirror.md#the-foreman) ends by calling it. That is the safety net for an event that was
missed.

Calls are serialized per project by a database lock, a Postgres advisory lock when hosted, so two never grant the same
slot, even with several API replicas. Nothing is kept in process memory.

### A hold that ends by itself

A harness's pause for usage ends at a set time, and a daily budget hold at 00:00 UTC. The first heartbeat of one of the
pool's runners after that time calls `start_next`, so work resumes within about 30 seconds.

Why the heartbeat: it already comes every 30 seconds, so nothing new polls the database. A pool with no runner connected
could start nothing anyway.

### No timers in the API

The API never schedules work on an in-process timer, neither a sleep until a due time nor a periodic loop. Time-based
work is started from outside it: by [the foreman](task-mirror.md#the-foreman), a service of its own, or by Temporal.

Why: the API runs as several instances, so each would fire, and long-lived tasks in its event loop starve its requests.

## Order

Each project's ready tasks are ordered by priority, then a due [scheduled task](scheduled-tasks.md) before any other,
then issue number (any other internal task after every issue), then id. One start in four may go to a [background
run](#background-runs).

A task's priority is `urgent`, `high`, `medium` or `low`. One without a priority is `medium`, but a scheduled task's is
`high`, and no work type has a default of its own.

A task's priority is its own: an urgent task does not pull forward what it waits on. The [planner](planning.md#triage)
offers to raise the blockers instead, and nothing is raised unless a person agrees. A blocker nobody raised runs in its
own turn, and the urgent task waits for it. That is accepted.

Why: a priority inherited through links has to be worked out again across every linked task at each change. Few tasks
carry a priority, so it seldom changes the order.

The pick reads a page of a project's tasks at a time in this order, with what holds a task by itself (not ready,
`fact:needs-human`, a dependency, a run in progress) left out by the query, and stops at the first 10 nothing holds or
after a few pages. A project whose first pages are all held in ways the query cannot see (a parent not ready, the
failure cap) starts nothing that time. The pick need not be perfect; it must cost the same however many tasks are ready
([Scale](overview.md#scale)).

Priority comes only from the tracker. There is no manual reordering.

Priority only orders which ready task starts next. It never preempts a run and never bypasses a cap or a pool's pause.
**Run now** starts a task by hand, where [its rule](ui-tasks.md#run-now) allows.

Projects are ordered independently. A [runner pool](runner-pools.md) belongs to one project and serves no other, so
projects never compete. The factory has no pool of its own.

## Dependencies

An issue runs only when every issue it depends on is done. A dependency is done when its issue is closed as completed,
or when it is a merged PR. What counts as a dependency in each tracker is in [Task
tracker](task-tracker.md#dependencies).

**Blocked-by links stay strict.** A blocker closed for any other reason (not planned, duplicate) does not unblock its
dependent: fact adds `fact:needs-human` to the dependent, comments which blocker it was, and never starts it on its own.

**A [human task](planning.md#human-tasks) is a dependency like any other.** It is never a candidate itself. What depends
on it starts once a person closed it as completed.

**A blocker fact cannot read holds its dependent.** A dependency or parent in a repository no project syncs cannot be
known done, so fact adds `fact:needs-human` to the dependent and comments which reference it is.

**A link into a private repository counts like any other.** A task waits on a blocker, a parent or a sub-issue in
another repository whether that repository is public or private. fact reads a task's links with access to every
repository its projects sync under the same GitHub account, not to the task's own alone. When GitHub shows that a task
has a blocker fact cannot see, the task is held in the same way, and the comment says a blocker is hidden rather than
naming it. A hidden link is never read as no link: the task would start before the work it waits on.

## Parent issues and sub-issues

A *parent* is an issue that has ever had sub-issues, closed ones included.

**The parent's label is the gate, transitively.** A sub-issue runs only when it and every ancestor are `fact:ready`. A
ready sub-issue under a `fact:planned` parent waits, so approving a plan is one label change on the parent.

**An ancestor's dependencies hold its sub-issues.** A sub-issue also waits on every ancestor's own dependencies: its
blocked-by links and `Depends on` lines, not its sub-issues. One blocker on a parent holds its whole plan, which can be
`fact:ready` meanwhile and starts by itself once the blocker closes as completed.

That wait shows on the sub-issue as a dependency naming the blocker. Run now is off for it as for any dependency, unless
the person overrides dependencies, and the strict handling above applies to it unchanged.

**Sub-issues are dependencies of their parent.** Only open ones count: a closed one, whatever its close reason, is out
of the parent's way.

**The work type decides whether a parent runs.** Once no sub-issue is open and the parent is `fact:ready`:

- a parent with a work type (`type:feature`, `type:bug`, `type:chore`, `type:incident`) runs as a normal task, for
  example an integration or verification pass;
- a parent with none is closed as completed without a run, with a comment.

A leaf without a work type still runs, as a `feature`.

**Epics are for people.** `type:epic` says the issue holds a plan, and fact never reads it. A parent of epics is an
epic.

A parent with work of its own carries both `type:epic` and its work type, plus a `complexity:*` and acceptance criteria.
A parent without work carries `type:epic` alone.

Why two labels may sit together: with one `type:*` per issue, a parent would have to choose between showing as an epic
and having its final pass run, and labeling it an epic would close it without running its work.

## The label is the hold

An issue the scheduler will not start for a reason only a person can lift always carries `fact:needs-human`. So
`fact:ready` without it means the scheduler starts the issue once its ancestors, dependencies and caps allow. The one
exception is a [chat open on it](planning-sessions.md#the-scheduler-leaves-the-task-alone), which shows in fact alone:
it needs no answer, and ends when its person settles it.

Why: a hold kept only in fact's tables tells no one. The issue still reads ready while nothing will ever start it.

Only a person clears the hold: by answering the gate or the held task, on its card or at the [end of its
chat](planning-sessions.md#how-a-chat-on-a-task-ends), or removing the label by hand. A run's end never releases a held
task. It removes the label only when it closes the task.

A run end that the scheduler does not retry adds the label, keeps `fact:ready`, comments why and how to release it, and
sends `task_held`.

| Run end | Its task |
| --- | --- |
| `stopped` | Held |
| `needs_human` | Held |
| `succeeded`, its change set still open (`pr_opened`) | Held, but an AI edit's: its [chat](ui-chats.md#once-the-pr-is-open) waits for the person |
| `succeeded`, its PR closed without merging (`closed`) | Held |
| `failed`, below the cap | Retried, and holds nothing |
| `failed`, reaching `concurrency.max_failed_runs` (default 3) in a row, its chats not counted | Held, once |
| `succeeded`, its change set merged | Closed as completed |
| `succeeded`, no change set but a `tasks` output | Closed as completed, with a comment naming the keys it filed |
| `nothing_to_do` | Closed as completed with its reason. Its workflow may [tell a person](workflow-sdk.md#a-workflow-tells-a-person), who can then reopen it |
| A planning run's `stopped` or `nothing_to_do` | Nothing reported: a session left idle or paused keeps its [draft](planning-sessions.md#drafts) |

Failures in a row are counted back to the latest run a person started. Run history counts nothing else.

Run now is refused on a held task, in the UI and the API alike, with the reason. Why: a hold asks the person something,
and starting the task by hand does not answer it; the card's own buttons do, and the task starts from there.

An internal task carries the label on its mirror row and is held the same way.

A [human task](planning.md#human-tasks) carries the label from the start and nothing releases it: it leaves by being
closed.

## Run queue

The queue is a query, not a table: a project's runs asking for a slot, oldest first, then its ready tasks. Which pool
each one gets is decided at its grant.

Why not a stored table: it would be a second copy of readiness to keep in step with the tasks.

Why not a broker or pgmq: a message can be neither re-ranked nor retracted once its task stops being ready, and every
message would be checked again anyway. Temporal's task queue priority is coarse and leaves the queue invisible.

### A slot covers compute, not the whole run

The cap regulates runners and spend, which a run waiting on a person does not use.

A run holds a slot from its grant until it enters a long wait: a gate, a question or a review. It releases the slot
before the wait. When the wait ends with work to do, it marks itself `wants_slot` on its row and waits for the grant.

Waiting for CI is not a long wait. It takes minutes, and a red CI needs the workspace at once, so the run keeps its slot
and its workspace through it.

Work that needs no compute, such as a merge once CI is green, takes no slot. A run started by hand takes a slot like any
other.

A run in a long wait keeps no workspace and stays one run and one Temporal workflow, which costs nothing while it waits,
however long ([Runs](runs.md)). What the run waits on decides this, not a setting.

A run already under way always goes before new work.

A slot held by a run that ended, or that Temporal no longer shows running, is freed by the foreman's pass.

### Caps

A pool may have a cap, `max_concurrent_runs`, declared with the pool in its project's `.fact/project.yaml`. It counts
the runs holding a slot, on every machine of the pool. Left out, the pool has no cap, and its runners' free slots alone
limit it. There is no factory-wide cap and no separate project cap.

Why no default cap: a machine already says how many runs it takes, and a second number in the repository has to be
raised with every machine added. A person who wants to spend less than their machines can do sets one.

An elastic pool, whose compute is made for each run, such as [GitHub runners](github-runners.md), must state its cap: it
advertises no slots, so nothing else would limit it.

Every start and every slot asked back also stays within the pool's live capacity, capped or not: the free slots its
connected runners advertise. Only what a person starts or waits on goes past it (below). Extra work shows as Queued.

A runner's slots are [shared by its pools](runner-pools.md#a-machines-slots-are-shared-fairly), and grants are per pool,
so two pools may be granted the same last slot. The second run then waits for the machine's next free one.

A paused pool is unavailable, and an unavailable pool starts no new task. Who pauses one, and when, is in [Runner
pools](runner-pools.md). Runs already going are held too, at their next step that needs the runner: they give their slot
back and ask for it again, and no slot is granted in a paused pool. A pool is also paused for the runs whose harnesses
are [paused there](runner-pools.md#a-paused-harness-and-the-run), and for them alone.

A project that has spent its daily budget has its harnesses billed per call paused the same way, for it alone
([Budgets](runner-pools.md#budgets)).

A person's start never waits: it ignores the cap, the pool's capacity, its pause and the project's budget. A restart
(the run that replaces one an upgrade or a recovery stopped) is not a person's start: the cap, the capacity, the pause
and the budget all apply to it, and only the factory's [halt](operations.md#halt) refuses it besides.

A run a person waits on (planning, AI edit: a light workspace) also resumes past the cap, so it gets its slot at once
after every wait.

### Background runs

Scoring and benchmark runs are *background runs*. They take a slot like any run
([Experiments](experiments.md#background-runs-and-slots)). While no ready task waits, they use the free slots.

**While ready tasks wait, every fourth start is kept for a background run.** When none waits, the start goes to the next
ready task.

- Only one run started this way goes at a time.
- It never goes before an `urgent` task, a due scheduled task or a run asking for its slot back.
- Which one goes: a scoring run first, since results wait for it, then a benchmark run a person asked for, then the
  benchmarks' own timeline.

It is a fixed rule with no setting, worked out from the project's latest starts, so a restart changes nothing.

Why: a factory is meant to be busy. Behind every ready task, this work would wait for a moment that never comes.

### Usage limits

The harness's pause reacts before the account's limit is reached, which makes a refusal rare. A session the account does
refuse goes on with another harness, or waits for the reset; it is not a failure and does not count toward the failure
cap ([Runner pools](runner-pools.md#a-refused-session-goes-on-elsewhere-or-waits)).

No workflow handles usage: its code at most lists the harnesses it can run on, and the framework does the rest in one
place.

## Seeing what the scheduler will do

The preview shows what `start_next` would do, from the task mirror and the runners' heartbeats, without starting
anything. The UI's queue and `fact scheduler status` read the same one.

It shows, for each pool:

- its slots held and its connected runners: machine id, slots, free slots, last seen, paused until;
- why it takes no new run: none connected, or paused;
- the runs asking for a slot, served first, oldest first;
- the first 50 ready tasks of each project in start order, and why each one waits: a dependency, the cap, the failure
  cap, `needs_human`, no runner capacity, or its route answer ([workflow
  routing](workflow-routing.md#when-routing-fails));
- how many more ready tasks each project has.

The preview reads those 50 with the ordered, limited query the pick uses, whatever the number of ready tasks
([Scale](overview.md#scale)).
