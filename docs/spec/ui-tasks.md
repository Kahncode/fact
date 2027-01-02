# Tasks

The Tasks tab, a task's page, the one state a task shows everywhere, and what a person can do to a task from fact. Where
tasks come from is in [task-tracker.md](task-tracker.md), and the order they start in is in
[scheduling.md](scheduling.md).

## Tasks

The tracker owns tasks, so fact shows a short list with filters and sends people to the tracker for the rest. Two
actions matter at fact's level: **Run now** and **Mark ready**.

The list reads the [task mirror](task-mirror.md), never the tracker live.

Until a new project's [first sync](task-mirror.md#the-first-sync) is done, every view says "Reading tasks from GitHub…":
in place of the empty state, or above the tasks already read. A project with fact's own tasks never says it, as it has
no first sync. Why: an empty list would read as "you have no tasks".

### Views

The tab's sidebar has four views, each with its count where it has one:

| View | Shows |
| --- | --- |
| **Queue** (default) | What comes next: running now, paused, next up in the scheduler's start order, then held |
| **Scheduled** | The project's scheduled tasks |
| **All tasks** | Every task of the mirror, open and closed |
| **Finished** | Every closed task, newest closed first |

Views, filters and sorts are in the URL.

Every view loads 30 rows at a time, the next page as you scroll to the end, and its count. The server filters, searches,
sorts, counts and pages in SQL; the page never receives more rows than it shows.

Why: a project can hold thousands of tasks, and a list the server reads whole costs per view what the whole project
costs ([Scale](overview.md#scale)).

Every view uses one table with the same columns:

| Column | Holds |
| --- | --- |
| Task | Its key and title |
| Status | Its [state](#task-state) and, under it, what holds it or what its run does |
| Priority | Its priority |
| Type | Work type and complexity |
| Runs | The task's runs added up: count, machine time and known cost, "+?" when some cost is unknown, what waited on a person in a tooltip. It sorts by cost |

Rows have no actions, so a run starts where the task is in view.

What holds the whole project (it is paused, its fact version is out of range) is said once in the [problem
banner](project-problems.md), not on each row. Runner pools, caps and slots are not shown: a task waiting for a slot
reads Ready, #n in queue.

### Queue

The Queue has no filters: it is the whole queue, held tasks grouped under a heading per reason, such as Needs you,
Waiting on other tasks, Parent not ready, and Parents with open sub-issues.

The tasks the [daily budget](runner-pools.md#budgets) holds are under **Paused** too, a group of their own after Next
up: they are paused for another reason, which each row says.

A group shows only when it has a task: Needs you, Running, Paused, Next up and each held one. With none of them, the
view says "The queue is empty", or "No open tasks" when the project has none.

Why: an empty group says nothing the others do not, and it pushed what is there down the page.

**Paused**, under Running, lists the tasks whose run is [paused](runs.md#a-paused-run). They are not in Running nor in
its count, and not in Held: a held task has not started, while a paused run goes on by itself once capacity is back.

**Next up** numbers the first 50 tasks in start order (#1 to #50), as the scheduler's
[preview](scheduling.md#seeing-what-the-scheduler-will-do) does. A ready task past them reads Ready, In queue, with no
number, and the rest of Next up loads as you scroll. Each held group shows its count and loads its tasks as you scroll.

Why: a position is the preview's answer, and the preview reads a bounded number of tasks; past it the order still holds,
only the number is not computed.

Within the first 50, Next up goes on with an optimistic queue. A task held only by dependencies that are all queued,
running or done joins after them, in the scheduler's order, marked as optimistic because the scheduler decides when it
gets there. A task held for a person, at the failure cap, or under a parent that is not ready never joins.

A planned task not marked ready, and a scheduled task between its fires, are in no Queue group: All tasks lists them.

### Scheduled

Each row shows its cron, its next fire ("Running now" or "Due now" while a run goes or waits for a slot), its last run
and its status. The next fire is read from Temporal, and computed from the cron when Temporal cannot be read. Running
tasks come first, then due ones, then by next fire.

A scheduled task's page adds its cron, its next fire and a link to its file on GitHub. Its sidebar has the Ready switch
an issue has: off is Mark planned, on is Mark ready, and Mark ready is in its header while it is off. Mark ready never
makes it due, since its schedule does.

Run now is offered on it whether it is due or not, and whether it is on or off
([scheduled-tasks.md](scheduled-tasks.md)).

### All tasks

All tasks is searchable, and filtered by state, label, type, complexity and priority. Filters and sorts cover fact's own
fields and a text search over the mirror. Under a search, a notice links the same search in the task tracker, always the
more complete one.

The Type filter offers `human` beside the work types: the [human tasks](planning.md#human-tasks), which no work type
lists. The Label filter lists only the labels no other filter covers, so not fact's state labels (Status covers them),
nor the type, priority and complexity ones; `type:epic` stays.

Labels that a column already says (fact's own, type, priority, complexity) are not repeated; the others are plain muted
tags.

**Open in task tracker** is at the right of the page's title, beside **New task**.

A closed session task is hidden from the default list.

### Finished

Finished has the filters of All tasks without state and order, and loads 30 tasks at a time, the next page as you scroll
to the end. It shows how each task closed, its priority, its runs' count, machine time (never total time) and known
cost, and when it closed.

How it closed reads Merged when its last run's PRs merged, else Completed, Not planned or Duplicate.

## Task state

A task shows one state everywhere: the Tasks list, its page and the Queue.

Why: an idea, a draft and a planned task are one flow to the person who follows them, not labels on separate axes.

| State | Means |
| --- | --- |
| `Idea` | Not planned yet; may be planned, or marked ready as it is |
| `Planning` | A planning run is open on it, no work run goes, and it is not held |
| `Planned` | Planned and agreed; may be planned again or marked ready |
| `Ready` | The scheduler may start it |
| `Running` | A work run is going, whether or not a chat is open on it |
| `Paused` | Its run is [paused](runs.md#a-paused-run). It takes the place of `Running` alone: a run waiting on a person or a review keeps `Needs you` or `In review` |
| `Needs you` | Held for a person (`fact:needs-human`, or the failure cap), or its approved PR waits for a [deployment approval](change-sets.md#a-deployment-approval) |
| `In review` | Its PR waits for a review |
| `Done` | Closed as completed |
| `Dropped` | Closed without being done: not planned, or a duplicate |
| `Closed` | Its tracker deleted it or moved it elsewhere |

A [human task](planning.md#human-tasks) shows `Planned` while it waits on a dependency or an ancestor, its detail line
naming what, then `Needs you` once it is due.

A session task shows `Planning`, then `Done` or `Dropped`. A scheduled task shows `Ready`, or `Planned` when it is off.

What holds a `Ready` task is its detail line, never a state of its own:

- its place in the queue (#n in queue), or after the tasks it waits on;
- waiting on tasks, each a short link (`#12`, or `repo#12` in another repository) with a dot for its own status: the
  first few, then how many more, so a row stays as tall as the others;
- a parent not ready;
- [a chat open on it](planning-sessions.md#the-scheduler-leaves-the-task-alone);
- the project paused, its daily budget reached with no other harness to run on, its pool full or without a runner;
- an incompatible fact version, or a factory problem.

While a run goes, the line is the run's own words, linking to it: Starting, its stage, Waiting for you, Waiting for a
deployment approval, Waiting for review or for CI with the PR, or what paused it and until when. `Needs you` says why:
how the run ended, failed n times in a row, a task for a person, a deployment to approve. `Done` shows its merged PR.

A parent whose only open dependencies are its own sub-issues is being worked, not waiting: its line says "n open
sub-issues".

The UI writes these phrases from structured fields of the API, never from a sentence the API wrote.

The Tasks tab has one Status filter, on these states.

### Actions by state

| State | Actions |
| --- | --- |
| `Idea` | Plan, Mark ready, Drop |
| `Planning` | **Open chat**, with **Open the run** beside it |
| `Planned` | Plan, Mark ready, Drop |
| `Ready` | Run now, Chat, Drop |
| `Running`, `Paused` | Open the run |
| `Needs you` | Those of its [Needs you card](ui-inbox.md) |

A task being worked on has no Chat button: the header's [chats icon](ui-chats.md#a-chat-over-any-page) opens a chat
about it from its page.

Mark ready on an idea makes it a ready task: it is an idea no more. A human task is never marked ready, and has no Run
now either.

The button that opens a session with the agent has one name per situation, on every page and card: **Plan** up to
`Planned`, when there is work to plan; **Chat** once the task is past it, gates and held tasks included; **Open chat**
once its chat has started, whether its run is open or it holds a draft.

## Task detail

A task's page is laid out like a tracker's issue: a header, a main column and a sidebar. It shares its header with the
run page: the key over the title, the status chip, the runs' machine time and cost as its figures, an open PR near the
title, and the actions at the right.

**The main column** shows the Needs you card when the task needs a person, the description, then every run of the task,
newest first and whatever its workflow, with outcome, time, cost and PR.

The description is shown in full, as the tracker has it. fact never extracts sections from it, since bodies differ
between projects.

**The sidebar** shows:

- state and place in the queue;
- every run of the task added up: run count, machine time, cost, with the unknown costs counted apart;
- priority, type and complexity, then the other labels;
- relations: its parent and sub-issues, what it depends on and what it blocks, a long list folded to its first few until
  opened.

On an open issue the sidebar edits fact's labels: a Ready switch, and Priority, Type and Complexity, each a choice that
replaces the label of the same prefix (`type:epic` stays). A human task's type reads `human` and is not editable. The
change goes through the task source. Other labels are listed under them, read-only. A scheduled task's are read-only, as
its file holds them.

**The conversation** of the task shows as one thread, on this page and on the run's, each message with its author and
its source: the Inbox, the issue, a session, a note on an approval ([asking-a-person.md](asking-a-person.md)).

Opening a task shows the mirror's copy at once, body included, and reads it again from the tracker in the background.

**The main action** is Run now, or Open the run while a work run is going. Open in task tracker is beside it.

### Run now

Run now is on for a ready task with no open dependency, no work run going and no hold. An open chat does not turn it
off. Otherwise it is off and says why. The API decides, refuses the same starts with the same words, and the UI shows
its answer.

It opens a small form under the header, wherever it shows: an optional **Instructions for the next run** field and
**Start**. Enter starts. The instructions reach every agent session of the run that starts, and no later run.

## New task

**New task** is the Tasks tab's main action, in its page header. `c` opens it there, and the search box offers it there.
The app's header has none.

It opens an empty [chat](ui-chats.md): nothing is created before the person's first message.

## Drop

A person drops a task they will not do, from its page or, for an idea or a planned task, from its inbox item.

Why: runs file ideas faster than people triage them on GitHub. fact itself never drops a task.

Drop is offered only on a task that is `Idea`, `Planned` or `Ready`, whatever holds it. It is never offered:

- while a run is going or a planning run is open;
- on `Needs you`, where Done or Reschedule answers the run's end;
- on `In review`, where the PR is the task's work: close or merge it on GitHub;
- on a closed task, a scheduled task (its Ready switch turns it off) or a session task (Discard ends it).

It is a destructive button that opens a form under the header, with an optional note. There is no confirmation dialog,
as nothing is deleted.

Dropping closes the task as not planned:

- An issue is closed as not planned on GitHub, with a fact[bot] comment saying who dropped it from fact, then the note.
  Its labels stay.
- An internal task closes as dropped.
- The mirror is updated before the answer, so the page shows it at once.

fact reads the task afresh first and refuses when Drop no longer applies to it. A drop is recorded in the audit log, and
needs write access to the project.

Nothing else changes: a task the dropped one blocks keeps waiting on it, and a dropped parent's sub-issues stay open,
until a person changes them.

Drop takes one task at a time, with no bulk drop and no Reopen; an issue is reopened on GitHub.
