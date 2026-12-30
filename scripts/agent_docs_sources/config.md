# The config

A project's `.fact/project.yaml` says what the project is and how its tasks run. This page has the rules for it, for
scheduled tasks, experiments and prompts, then the schemas. Where a rule names `project_yaml` or `schedule_yaml` in the
SDK snapshot, that is the schema below.

## What `project.yaml` sets

| Key | Sets |
| --- | --- |
| `name`, `fact` | The project's name, and the range of fact versions its config works with, such as `>=$minor` |
| `extends` | The base its `.fact/` is laid over: `stock` for fact's own workflows |
| `repositories` | Every repository of the project, with its role and default branch |
| `task_source` | The tracker its tasks come from; without one it has only fact's internal tasks |
| `workflows` | `chat`: the workflow that runs the project's chats, planning included. A task's own is picked by the `route` hook ([Workflows](workflows.md)) |
| `pools` | Its runner pools, each with a name, a `priority` (0 by default: a run goes to the highest that can take it) and, if it needs one, a cap, `max_concurrent_runs` (none: its runners' free slots alone limit it; a `github` pool must state it) |
| `default_sandbox` | The sandbox of a workflow that names none ([Sandboxes](sandboxes.md)) |
| `step_defaults`, `budget_usd_per_day` | Limits on a step, and on a day's cost |
| `planning` | The paths a planning session may change ([Specs and tasks](planning.md)) |
| `classify` | The paths whose changes a person always reviews |
| `experiments`, `benchmarks` | What the project measures and compares |

A project being set up gets a starter `project.yaml` in its prompt. Keep the values that prompt gives.

## The rules

$rules

## The schema of `.fact/project.yaml`

`project.yaml` is read against this JSON schema. A key it does not name is refused.

$project_schema

## The schema of `.fact/schedules/<name>.yaml`

$schedule_schema
