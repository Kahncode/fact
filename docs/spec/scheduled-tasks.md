# Scheduled tasks

A scheduled task is recurring agentic work a project declares in its config, with a cron and the workflow it runs. This page covers how one is declared, switched off, fired and held.

It is an [internal task](task-tracker.md#task-sources): the factory is its source, so it never appears in the tracker, and no run closes it. Everything after a fire is the path every task takes: the mirror, `start_next`, slots, caps, pause, priority, holds, the failure cap and Run now.

## Declaring one

Each is one file, `.fact/schedules/<name>.yaml`, in the project's home repository.

| Field | Meaning |
| --- | --- |
| `title` | The task's title |
| `cron` | 5 fields, always UTC |
| `workflow` | The workflow it runs, named explicitly: the `route` hook is never called |
| `prompt` or `body` | The task's body, from a file in `.fact/prompts/` or written inline |
| `priority` | Default `high`. At equal priority a due scheduled task goes before every other task ([order](scheduling.md#order)) |
| `type` | The work type, default `chore` |
| `complexity` | Default `standard` |

Why `high`: people rely on a scheduled task coming at its time, and a busy project never reaches its low tasks. They cannot pile up, as each has one run at a time.

It runs on the project's runner pool. `fact.sdk.check` validates each file: the cron parses, and the workflow and the prompt exist.

Its key is `fact:<project>/<name>`, where `<name>` is the file's stem. Renaming a file makes a new task.

Deleting the file removes the task from the mirror. A row a run references stays, closed. A file whose key a task fact created already holds is skipped until it is renamed.

## Switching one off

A person turns a scheduled task off and on in the UI, with no commit. Off is `fact:planned` on its row, which the schedule sync leaves alone.

An off task ignores its fires. Nothing becomes due, so turning it on again starts nothing at once.

`fact:planned` on the row is the only switch. A new scheduled task is on.

Why no off switch in the file: two switches can disagree, and a task the file turned off was missing from the UI, where nobody could see it or run it by hand.

## The mirror row

The row is the task's truth, not a cache. Its title, cron, workflow and body come from the file on the home's default branch. fact alone writes its labels and whether it is due.

The task sync reads `.fact/schedules/` whole on each pass. So do a project going live and a hosted `push` webhook that touches `.fact/`, at once: it is one folder of small files.

## Firing

Each scheduled task has one Temporal Schedule with its cron, in its project's namespace. The API creates, updates and deletes it where it upserts or deletes the mirror row: the file is the only source and the Temporal Schedule a derived copy. `fact reset` deletes them with everything else.

A fire starts `fire_schedule`, a [built-in workflow](project-config.md#built-in-workflows) that the project's runner serves. Its one control activity tells the API, with the runner's pool token, that the task is due. The API marks it due and calls `start_next` for the project's pool.

A project with no runner connected fires nothing. Its tasks could not run anyway, and a fire missed is caught up as any other ([Due](#due)).

Why Temporal: [the API has no timers](scheduling.md#no-timers-in-the-api), the foreman's hourly pass is too coarse. Temporal times it durably.

Temporal never starts the project's workflow itself, because that would bypass `start_next`, its slots and its caps.

## Due

A due scheduled task is a candidate like a `fact:ready` issue. The run that starts while it is due, scheduled or by Run now, consumes the fire.

Fires coalesce. A task is due or not, so the fires during its open run, while it is held, while the project is paused or while the factory is down make one run once it is free.

A paused project holds its scheduled tasks as it holds its other tasks, and its Temporal Schedules are paused ([pausing a project](scheduling.md#pausing-a-project)).

## Runs

Each run cuts a fresh branch from the default branch, `fact/<safe key>-<run number>`, and gets no handoff note from the previous run: each fire is new work. A task still has at most one active run.

A fire is a run of one lasting task, not a new issue, which would be noise in the tracker, and not a run without a task, since every run has one.

## Holds

A run end that holds an issue adds `fact:needs-human` to the scheduled task's row and sends `task_held`. There is no issue to comment on. While held, the task does not run. **Reschedule** on its card releases it.

A run end that would close an issue leaves the scheduled task open and free until the next fire. A `nothing_to_do` end holds nothing: it removes `fact:needs-human`, and the task stays on its schedule.

Notifications are those of any run, with nothing special for scheduled ones.

## In the UI

Scheduled tasks are in the project's Tasks tab like any task, and its Scheduled view lists them ([Tasks](ui-tasks.md)). A task whose file names a `prompt` shows that prompt's text as its description, read when its page opens: the text a run gets.

## Report tasks

A scheduled task may run the `report` workflow, which investigates and changes no code. Nobody is in the loop, so it has no planning session.

An agent explores the code with one subagent per axis. Its summary is the report, shown on the run's page, and the tasks it proposes are filed at once as `planned` or `idea` tasks, never `ready` ones.

It sends one [notification](workflow-sdk.md#a-workflow-tells-a-person) per report, never one per task: its title says how many tasks there are to review, and its body is the summary and a link to each task. **Plan these tasks** starts one chat that goes through all of them with the person, plans those worth doing and [closes](planning-sessions.md#closing-tasks) the rest. A report that found nothing says so in its notification, with what it checked and no button.

Why one: the findings of a report are weighed against each other, and a person who opens them one by one starts as many chats. Why an empty report tells it too: silence would look the same as a report that never ran.

It only creates tasks, and never edits, closes or links to one it did not file, since an injected agent must not touch the others. A run with no finding files nothing and ends `succeeded`.

The agent cannot ask a person. A blocked one ends the run `needs_human`, which holds the scheduled task.
