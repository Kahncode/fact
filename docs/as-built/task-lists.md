# Task lists

How a project's tasks are listed, filtered, counted, placed in the queue and searched. What the page shows is in the spec: [the Tasks page](../spec/ui-tasks.md).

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

What SQL cannot decide of runs is read first as small sets of keys (`task_facts.py`): the tasks whose run waits at a gate or for a review, those at the failure cap, and those a chat is open on. The rules stay the scheduler's own in Python, over the few tasks whose newest run can hold them.

## The queue

A task among the preview's first 50 has the position the preview gives it. A ready task past them has its holds decided the same way (`candidates.held_tasks`) and no position.

`optimistic_queue.py` decides which held tasks of the preview join Next up, and after which. They are listed there and not among the held, so both counts are the server's. A task waiting on a [hidden link](task-mirror.md#hidden-links) never joins, as nothing tells when that one is done. Next up lists the numbered tasks, then those that join, then the other ready tasks in start order.

A paused project's ready tasks that nothing else holds stay in Next up, none counted as startable now.

## Search

`GET /search` finds projects by name, tasks, and runs by id prefix or by their task. It reads the mirror only, never a tracker, and searches only the projects the viewer may see. Bodies, comments and transcripts are not searched. It returns 5 projects, 5 tasks and 5 runs by default, at most 20 of each (`limit`). `project` searches one project alone, and `benchmarkable` keeps only the tasks that can be [added to the benchmarks](experiments-and-benchmarks.md#benchmarks).

A task matches by key, by issue number in any project, or when every word is in its title, in any order. An exact key or number comes first, then a title that starts with the text, then the rest; open before closed, then the most recently updated.

## Open tasks for deduplication

`GET /projects/{project}/open-tasks` lists a project's open idea, planned, ready and human issues for a run that checks its follow-ups and human actions against them (an issue labelled `type:human` is in the state `human`, whatever else it carries). It gives the first 600 characters of each body and says when there is more. It lists at most 300 tasks, the most recently updated first, and counts the rest, so the answer fits a Temporal payload. Internal tasks are left out.
