# Internal tasks

Tasks whose source is the factory itself, keyed `fact:<project>/<name>`: scheduled tasks, declared in a project's `.fact/schedules/`, and tasks fact creates. Covers their rows, how schedules fire, and their runs.

## Two sorts of internal task

Both live in the [task mirror](task-mirror.md), where the row is the task's truth, not a cache. A `cron` on the row tells them apart.

| | Scheduled task | Task fact created |
| --- | --- | --- |
| Is | recurring work, each fire new | one piece of work, like an issue |
| Ready | while due (`due_since` is set) | from its creation until closed |
| Closed | never, while its file exists | by a run that ends `merged`, `completed` or `nothing_to_do`, or by Drop |
| Branch | `fact/<safe key>-<run number>`, fresh for each run | `fact/<safe key>`, shared by its runs |
| Handoff note | none | the last run's, as for an issue |

They share one key space, one source and one row shape, so holds, releases and the Tasks page treat them alike.

A row holds the fields an issue gets from its labels, and the body. Acceptance criteria are parsed from the body as for an issue. Internal tasks have no parent and no dependencies, and their text is always trusted: it comes from the repository or from fact.

### The internal source

`InternalTaskSource` (`core/src/fact/core/tasks/internal.py`) writes only labels and closing, both on the row. Comments, PR links and status moves are logged and do nothing: there is no tracker to write to.

The API writes the rows in its own session. The worker, which never touches the database, writes them through `POST /tasks/{key}/labels` and `/close`. A 404 there means the schedule's file is gone, and is logged.

Releasing a hold on an internal task removes the label from its row, from its Needs you card or its page.

## Scheduled tasks

A project declares one scheduled task per file, `.fact/schedules/<name>.yaml`; the fields are in [configuration](configuration.md). `cron` has 5 fields and is always UTC, which keeps fire times free of daylight-saving ambiguity. There is no timezone field.

`croniter` parses the cron: it is the maintained, widely used parser of 5-field expressions.

The priority defaults to `low`, so maintenance yields to tracker work in the pool.

A cron that can never fire, such as `0 6 31 2 *`, passes the check: only its syntax is checked.

### Reading the files

A project's schedule folder is read from its checkout, else from its home's default branch on GitHub, at three moments:

1. Each sync pass reads every active project's folder: the safety net for a lost delivery or a failed read.
2. A project going live reads its own at once, whatever its task tracker: from New project, from a push, or from a sync pass (`api/src/fact/api/onboarding_activation.py`).
3. A `push` to an active project's home default branch reads its own when a pushed commit adds, changes or removes a file under `.fact/`. When the payload cannot tell which files changed (a forced push, a new branch, no commit listed, a list at GitHub's limit of 2048, a commit without its file lists), it reads too. A project the same push made live is read once (`api/src/fact/api/webhooks/pushes.py`).

The last two go through `api/src/fact/api/schedule_reads.py`: the files into the mirror, the rows they can move [recomputed](task-mirror.md#what-is-computed) and committed, then Temporal's Schedules brought in step, as a pass does for that one project. A failure there (GitHub, Temporal, a write conflict with a pass doing the same) is logged and leaves the project live and the push recorded, for the next pass to catch up.

Each enabled file becomes one row. The file gives every field but the labels and `due_since`, which are fact's own and are kept.

| The file | The row |
| --- | --- |
| is gone, renamed or `enabled: false` | is removed, its hold resolved; kept closed when a run references it |
| does not parse | stays as it was, hold included: a typo must not drop a task that has runs |
| has a name no key can hold | is not made, with a warning |
| has the name of a task fact created | is not made (`task_sync_schedule_name_taken`) until the file is renamed, since the created task's body is in no file |

A folder that cannot be read changes nothing. Nor does a home without a checkout while the App is not configured or its rate budget is low.

### Firing

Temporal owns the clock and the API decides what starts. Temporal never starts a project workflow itself, and the API has no timer.

1. Each read of the files above keeps one Temporal Schedule per scheduled task, `fact-schedule-<project>-<name>`, on the row's cron in UTC (`api/src/fact/api/schedule_firing.py`).
2. At each fire, the Schedule starts the `fire_schedule` workflow with the task's key, on the `factory` queue.
3. Its one activity calls `POST /tasks/{key}/fire`.
4. The route sets `due_since`, then fills the project's pool. The scheduler starts the task like any other.

Fires coalesce: a fire while the task is already due changes nothing.

A task with no row answers 404, which fails the workflow without a retry. The next pass deletes its Schedule.

### Keeping the Schedules in step

A Schedule is in step when its note matches: the key, the cron and `SCHEDULE_FORMAT`. Raise that constant with any change to the action or spec fact builds, and every existing Schedule is rewritten at the next pass.

Every `fact-schedule-*` Schedule without a row is deleted. Temporal out of reach skips all of this until the next pass.

Two tasks can want the same id, such as `a` + `b-c` and `a-b` + `c`. The second is logged `schedule_id_collision`, at error level, and does not fire.

`fact reset` deletes the Schedules first.

### The worker that fires

The current control worker serves `fire_schedule` and its activity, unversioned, so no upgrade has to drain it. It stops at the config round after a newer generation is recorded, so two builds never share its tasks.

### Switching one off and on

A person switches a scheduled task from its page, with no commit.

- **Off** (`POST /projects/{project}/tasks/{key}/planned`) adds `fact:planned` to its row and drops a fire no run consumed.
- **On** (`POST .../ready`) removes the label. Nothing starts until the next fire.

While off, the task ignores its fires, and the fire's answer says `ignored`. Run now still starts it. `enabled: false` in the file is the off switch in code.

Both routes answer 422 for a task fact created, and Mark planned does for an issue too.

### Starting one

The run takes the workflow its file names and is never routed. Its body is the file's `body`, or the text of `.fact/prompts/<prompt>.md` read when the run starts, passed as it is and not rendered as a template.

The run consumes the fire: `due_since` is cleared in the commit that inserts the run, for the scheduler and Run now alike. A crash between the two can neither lose the fire nor start it twice.

A start that fails gives the fire back, unless the task was switched off meanwhile. A start that timed out but did reach Temporal gives it back too, so the task can then run once more than it fired.

### What the pages show

The task list and a task's page carry its schedule: the cron, the next fire and a link to the file. The next fire is read from the Temporal Schedule, within 3 seconds, else computed from the cron.

## Tasks fact creates

`create_internal_task` (`api/src/fact/api/internal_tasks.py`) adds a task with a title, a body, a work type and a priority, ready at once. A key already taken raises `InternalTaskExistsError`.

It has no route of its own. Its callers are planning sessions started from scratch, AI edit (a new project's setup included), experiment analyses, benchmark tasks and scorer tasks.

The task sync never touches such a row.

A created task may name its workflow; else its project's `route` hook routes each run. Once closed, every start of it is refused.

### Tasks that never queue

Four sorts are never offered to the scheduler as ready tasks, however open they are:

- a planning session's task (`plan-<n>`, or `edit-<n>` for AI edit), which runs only its session ([interactive sessions](interactive-sessions.md));
- a scorer's task and a benchmark task, which start only as background runs ([experiments and benchmarks](experiments-and-benchmarks.md));
- an experiment's analysis task, which starts from its page or its own cron.

### Subject

A task may have a subject: the project it works on when that is not its own. The factory project's tasks use it to work on another project ([factory project](factory-project.md)).

The run clones the subject's repositories, and its home is the subject's. It still belongs to its own project, and runs that project's workflows. An unregistered subject answers 404.

Which repositories the run gets depends on the subject:

- an onboarding subject's are its registered rows, since nothing of its `.fact/` is read yet;
- an AI edit's and an analysis's is the subject's home alone, also from its row, because its `.fact/` may be refused. When the branch is unknown, it is `main`.

The workspace and the run's GitHub tokens hold only the repositories the API admitted, the subject's included.

An AI edit and an analysis work for their subject: the run goes on the subject's runner pool and counts in its Insights. An AI edit of a subject whose config does not parse or validate goes on the factory's pool ([factory project](factory-project.md)). Otherwise a subject without a pool fact knows, or on a `github` pool, refuses the start (409): a GitHub job loads the project's own version, never the factory's.
