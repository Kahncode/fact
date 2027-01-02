# Task lists

How a project's tasks are listed, filtered, counted, placed in the queue, shown one by one and searched. What the page shows is in the spec: [the Tasks page](../spec/ui-tasks.md).

Three routes (`api/src/fact/api/routers/task_lists.py`) read the [task mirror](task-mirror.md), never the tracker:

| Route | Answers |
| --- | --- |
| `GET /projects/{project}/tasks` | A page of at most 30 tasks matching a `TaskFilter`, the filter's `total`, and how many match among the open and the closed tasks |
| `GET /projects/{project}/task-queue` | The count of each group of the Queue view, and what holds the whole project |
| `GET /projects/{project}/task-labels` | Every label the project's tasks carry, for the Label filter |

## What a list reads

The database filters, orders, counts and pages (`task_list.py`, `task_list_sql.py`). A list then reads, for its page alone: the rows, their sub-issues, their newest runs, totals and schedules, and the states of the tasks they wait on. A page with a ready task, or of one group of the queue, also reads the scheduler's [preview](scheduler.md#preview), at most 50 more rows, for its place in the queue.

Why: the page refetches on every change, so a list that read the whole project cost the whole project per open tab and change.

## A state is a SQL condition

`api/src/fact/api/mirror/conditions.py` is the one place that writes a task's state in SQL, over its row's columns and the project's runs going. It decides what `open_state` (`core/src/fact/core/tasks/views.py`) decides of a row already read. `api/tests/test_task_states.py` checks both over one table of cases.

What blocks a task is stored on its row (`gated_by`, `waiting_on`, `waits_on_hidden`, `waits_on_open`, `waits_on_sub_issues`), so no condition walks other tasks. Whether it has sub-issues is a lookup in its [links](task-mirror.md#what-the-mirror-holds).

`task_groups.py` adds the two answers that depend on the project's runs too: a task's group in the Queue view, and the one state the UI shows (`shown_state`, the Status filter). `web/src/lib/task-status.ts` writes the same state for a row: change both together.

What SQL cannot decide of runs is read first as small sets of keys (`task_facts.py`): the tasks whose run waits at a
gate or for a review, those whose run is [paused](runner-pools.md#a-paused-run), those at the failure cap, and those a
chat is open on. The rules stay the scheduler's own in Python, over the few tasks whose last runs can hold them.

`needs_you` keeps the tasks that wait on a person, or the others: an open notification of the task, or of one of its runs, in the same project, asks something and is no [project problem](project-problems.md). It is one subquery (`task_needs.task_needing_you`) over the notifications the runs list's `needs_you` reads, so the two agree.

## The queue

A task among the preview's first 50 has the position the preview gives it. A ready task past them has its holds decided the same way (`candidates.held_tasks`) and no position.

`optimistic_queue.py` decides which held tasks of the preview join Next up, and after which. They are listed there and not among the held, so both counts are the server's. A task waiting on a [hidden link](task-mirror.md#hidden-links) never joins, as nothing tells when that one is done. Next up lists the numbered tasks, then those that join, then the other ready tasks in start order.

A task whose run is paused is in the Paused group and not in Running, nor in its count. A run waiting at a gate or for
a review keeps its own group and state, and a task with an open planning run and no work run is Planning, at its own
place in the queue.

A paused project's ready tasks that nothing else holds stay in Next up, none counted as startable now.

## Tasks page

`GET /projects/{project}/tasks` gives each open task its place in the queue, by the scheduler's own preview and rules, so the page and the scheduler cannot disagree.

| Place | Meaning |
| --- | --- |
| `running` | it has a run queued, running or waiting, [paused](runner-pools.md#a-paused-run) or not |
| `next` | the scheduler would start it as soon as a slot is free, at its position when it is among the preview's first 50 |
| `held` | ready, but something holds it, with the reason |
| `not_ready` | not marked ready |

A held task shows its own hold even when its whole project is paused or held.

Each task carries the run its state is read from (`last_run`, `fact.api.task_chat_runs`): a work run going, whatever
chat is open; else a planning run going; else the newest. It has its trigger (so an open planning run shows as
planning), its PRs, and, while it goes, its stage, what it waits for and what paused it.

Closed planning session tasks are left out of the closed list unless it is filtered to a state only closed tasks have. The tasks of scorers, benchmarks, analyses of experiments and comparisons, and gates' chats are in no list.

`GET /projects/{project}/tracker` links the tracker's own task list and its search for the page's text and filters.

## One task's page

`GET /projects/{project}/tasks/{key}` answers from the mirror row. The issue is hydrated after the response, only when the row was synced more than 60 seconds ago, so the UI's refetches do not each read GitHub. An edit made on GitHub can therefore show one look late.

A task the mirror lacks, or holds without a body, is read from its source and hydrated before the answer.

Only a person who may write the project makes fact read the tracker. Anyone else reads the mirror alone and gets 404 for an issue it lacks, so an anonymous read never calls GitHub.

The page adds what the task needs from a person (the newest open notification that asks for something), the planning run that created the task, and the task's runs.

`POST /projects/{project}/tasks/{key}/sync` hydrates an issue now. It answers 422 for an internal task, whose row is already its truth.

## Search

`GET /search` finds projects by name, tasks, and runs by id prefix or by their task. It reads the mirror only, never a tracker, and searches only the projects the viewer may see. Bodies, comments and transcripts are not searched. It returns 5 projects, 5 tasks and 5 runs by default, at most 20 of each (`limit`). `project` searches one project alone, and `benchmarkable` keeps only the tasks that can be [added to the benchmarks](experiments-and-benchmarks.md#benchmarks).

A task matches by key, by issue number in any project, or when every word is in its title, in any order. An exact key or number comes first, then a title that starts with the text, then the rest; open before closed, then the most recently updated.

## Open tasks for deduplication

`GET /projects/{project}/open-tasks` lists a project's open idea, planned, ready and human issues for a run that checks its follow-ups and human actions against them (an issue labelled `type:human` is in the state `human`, whatever else it carries). It gives the first 600 characters of each body and says when there is more. It lists at most 300 tasks, the most recently updated first, and counts the rest, so the answer fits a Temporal payload. Internal tasks are left out.
