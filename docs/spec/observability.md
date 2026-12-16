# Observability

What fact records about a run so that every step can be inspected, what it measures, how long it keeps it, and what stops a step that goes wrong. fact's own errors and product events are in [telemetry](telemetry.md).

Every step attempt writes one row with its timing, tokens and cost, plus a log and a transcript. The UI reads these. Temporal's history is only for debugging the engine.

Every past run stays inspectable: its stages, every step attempt, and each attempt's log, transcript and artifacts.

## How data flows

A step reports to the factory's API when it starts and when it ends. Each attempt is one row, with a short name that tells apart steps sharing a stage, such as the checks `lint` and `test`.

### Inputs

A row's inputs are what the attempt received, recorded at its start, whole and structured.

| Step | Its inputs |
| --- | --- |
| Agent | The context values, the harness, the model, the prompt's name and template, the session it resumes, and the rendered prompt |
| Script | Its command, its repository and its input |
| Check | Its name, repository and commands |
| Gate | Its stage and details |
| Workspace, push, CI wait | The task and repositories, the branch, or the PR and its head |

An input too large for the row is stored as an artifact, whole, and the row names it.

A context that fact had to cut carries the cut's notice, which the agent reads. The cut is listed in the step's warnings, shown in its log and at the top of its panel. Nothing is cut silently.

Nothing else about a step goes in the database.

### Files

Logs, transcripts, large inputs, diffs and other artifacts are files in the artifact store, under the run, the step and the attempt. The row keeps only their keys, and no log, transcript or diff travels in a Temporal payload.

The handoff note a run leaves at its end is stored per run.

### Live output

While a step runs, the runner uploads its new log and transcript text about once a second, and open panels receive it as it arrives. The upload at the step's end is the final reconcile.

An interactive turn goes faster, since a person is reading: its events are pushed as they are read, every 100 ms instead of every 2 s.

## What is measured

| Measure | Per | Note |
| --- | --- | --- |
| Machine time | Step attempt, run | An activity's start to its finish |
| Human wait time | Gate, run | Opened to answered, kept apart from machine time |
| Queue time | Step | Scheduled to started. Shows a saturated worker |
| Tokens and cost in USD | Step attempt, run, project, day | From the harness only |
| Turns and peak context | Step attempt, run | Turns are model calls over the session. Peak context is the input of its largest turn, and a run shows its largest step |
| Interactive turn timings | Interactive turn | How the agent started (`warm`, `cold_start`, `cold_resume`) and each phase from the person's message: slot wait, workspace, session restore, agent start, first token, model, checkpoint, total |
| Attempts and loops | Step, run | For example, implementation ran 3 times before tests passed |
| Runtime versions | Agent step | The harness CLI's version and the model the provider served, beside what the code asked for, marked on charts where they change |
| Scores | Run | Named numbers that scorers write about a finished run: [experiments](experiments.md) |
| Human touches | Run | Gate answers, extra instructions, manual commits |
| Outcome | Run | `succeeded`, `nothing_to_do`, `failed`, `needs_human` or `stopped`, whatever the workflow: [runs](runs.md) |
| Outputs | Run | What the run produced: a change set, a deployment and its URL, tasks, a proposal, a project |

A cost the harness did not report is unknown, never estimated. Why: [Unknown cost is null](../adr/2026-11-27-unknown-cost-is-null.md).

A change set's open, merged and closed are states of that output, not outcomes of the run.

An interactive turn's timings record only the phases that applied. They are aggregated against two targets: a warm turn adds about 2 s to the model's time, and a cold resume reaches its first token within 10 s.

## Retention

The hosted factory keeps logs, transcripts, saved agent sessions and other artifacts forever, like rows.

Storage costs little at fact's size, and Insights, the public view and handoff notes read them.

This is revisited when storage costs show. The choice then is a daily cleanup of the artifacts of runs that ended more than a set number of days ago, with rows, steps and costs kept, and not a setting per project.

A local factory is cleaned by hand: `fact cleanup` deletes the artifacts and step logs of ended runs and keeps their rows ([operations](operations.md)).

Hosted Temporal keeps closed workflows 14 days. Sentry and PostHog have their plans' retention.

## Monitors

fact uses the limits that already exist rather than a progress detector of its own.

| Limit | Provided by |
| --- | --- |
| Turns | The harness's own flag, or the harness that stops its agent |
| Time per step | Temporal's activity timeout |
| A stalled process | Temporal's heartbeat timeout: the activity is killed and retried |

A tripped limit ends the step with a typed outcome and shows on its node in the run graph.

A step's default limits are the SDK's, overridden in `.fact/project.yaml`: [project config](project-config.md).

## Seeing what the scheduler will do

A preview shows what the scheduler would start next and why each other task waits, without starting anything: [scheduling](scheduling.md).

While any run is queued, running or waiting, the worker keeps a Windows PC from sleeping (`worker.keep_awake`, on by default).
