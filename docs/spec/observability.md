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

While a step runs, the runner uploads its new log and transcript text, about once a minute while someone follows the step and every 5 minutes while nobody does, and open panels receive it as it arrives. The upload at the step's end is the final reconcile.

Why so seldom: the hosted store logs every upload, and log ingest is billed past the plan's quota. Following a step closely matters less than that cost.

An interactive turn goes faster, since a person is reading: its events are pushed as they are read, every 100 ms instead of every 2 s.

## What is measured

| Measure | Per | Note |
| --- | --- | --- |
| Machine time | Step attempt, run | An activity's start to its finish |
| Human wait time | Gate, run | Opened to answered, kept apart from machine time |
| Queue time | Step | Scheduled to started. Shows a saturated worker |
| Tokens and cost in USD | Step attempt, run, project, day | Tokens from the harness, or from a script that [reports the models it calls](workflow-sdk.md#step-protocol). The cost too, except Codex's, which is [estimated](harnesses.md#configured-per-step-in-project-code) |
| Turns and peak context | Step attempt, run | Turns are model calls over the session. Peak context is the input of its largest turn, and a run shows its largest step |
| Interactive turn timings | Interactive turn | How the agent started (`warm`, `cold_start`, `cold_resume`) and each phase from the person's message: slot wait, workspace, session restore, agent start, first token, model, checkpoint, total |
| Attempts and loops | Step, run | For example, implementation ran 3 times before tests passed |
| Runtime versions | Agent step | The harness CLI's version and the model the provider served, beside what the code asked for, marked on the benchmark timeline where they change |
| Scores | Run | Named numbers that scorers write about a finished run: [experiments](experiments.md) |
| Human touches | Run | Gate answers, extra instructions, manual commits |
| Outcome | Run | `succeeded`, `nothing_to_do`, `failed`, `needs_human` or `stopped`, whatever the workflow: [runs](runs.md) |
| Outputs | Run | What the run produced: a change set, a deployment and its URL, tasks, a proposal, a project |

A cost is what the harness or the script reported, else, for Codex alone, an estimate. Without either it is unknown, never 0. Why: [A cost no harness reports is estimated](../adr/2026-12-27-a-cost-no-harness-reports-is-estimated-from-a-price-table.md).

A change set's open, merged and closed are states of that output, not outcomes of the run.

An interactive turn's timings record only the phases that applied. They are aggregated against two targets: a warm turn adds about 2 s to the model's time, and a cold resume reaches its first token within 10 s.

## Retention

The hosted factory deletes a run's files 30 days after the run ended: logs, transcripts, prompts, diffs, CI logs, saved agent sessions, [files in chats](chat-files.md) and every other artifact. One rule covers every file and every project, with no setting per project.

Rows stay forever: runs, steps, costs, scores, outputs and conversations. Insights keeps all its numbers, and an old run still opens. Where its output would be, it says the files were deleted.

- The 30 days count from the end of the run. A run that has not ended keeps its files, however old it is.
- The handoff note of a task that is still open stays, since the task's next run reads it.
- What reads an old run's files goes on without them: a session that cannot be restored opens a new one, and an experiment's analysis leaves out the transcripts that are gone.

Why: the files grow with every run and their value fades quickly, while the rows are small and are the history. Keeping everything stored about half a gigabyte a day with two projects. Thirty days leaves time to look into a run, and one rule is simpler than one per type of file.

A local factory is cleaned by hand: `fact cleanup` deletes the artifacts and step logs of ended runs and keeps their rows ([operations](operations.md)).

Hosted Temporal keeps closed workflows 14 days. Sentry and PostHog have their plans' retention.

## Monitors

| Limit | Provided by |
| --- | --- |
| Turns | The harness's own flag, or the harness that stops its agent |
| Time per step | The worker, which stops the step at its limit |
| A dead worker | Temporal's activity timeout, the step's limit plus a margin |
| A stalled process | Temporal's heartbeat timeout: the activity is killed and retried |

A step's default limits are the SDK's, overridden in `.fact/project.yaml`: [project config](project-config.md).

### A limit pauses an agent session

When an agent session reaches its step's time or turn limit, the worker stops it itself, the way it stops a session when the worker shuts down: the agent gets a signal and a short grace period, then the harness collects its result, transcript and usage, and the checkpoint commits what the workspace holds. The step then resumes the same session with a note: it reached its limit, its work so far is committed, and it goes on from where it is. Each resumed stretch gets the step's limits again.

Temporal's activity timeout is the step's time limit plus a margin of 5 minutes, enough for the stop, the collection and the last heartbeat. It fires only for a worker that died, never during a clean stop.

Why: planning sizes a task by an estimate, and a task bigger than its estimate is normal work, not a failure. Failing it throws away the hour already spent and holds the task for a person who has nothing to decide.

### The guard on resuming

A session resumes past its limit only while it makes progress, and only a bounded number of times:

- **Progress**: the stretch that reached the limit changed the workspace: a new commit, or a different diff of the clones from the stretch's start. A stretch that changed nothing ends the step.
- **The bound**: at most `max_continuations` resumes (`step_defaults`, 3 by default), so a step runs at most four times its limit.

The guard ends the step `stopped_by_monitor`, its log naming the limit, its value, the stretches that ran and why it stopped ("ran 4 × 60 min", "the last 60 min changed nothing"). The run's end then follows as for any step that did not pass.

A resume past a limit is not a failure: it does not count toward the task's [failure cap](scheduling.md). A run the guard ends counts once, as any failed run does.

Why progress and a bound, not more time: a session that keeps changing the workspace is working, and a fixed ceiling would fail it at an arbitrary point; one that changes nothing for a whole stretch is stuck, and more time only costs more. The bound caps what one step may cost whatever it does.

### A shell step at its limit

A shell step has no session to resume. At its limit the worker stops its command and the step ends `stopped_by_monitor`, its log saying it ran past its limit (`ran past its 15 min limit`), with the command's output up to that point.

### A limit is shown as a limit

A step stopped or resumed at a limit says so on its node in the run graph and in its log: `reached its 60 min limit, resumed (2 of 4)`, or the guard's reason. It never shows Temporal's error or a cancellation in its place.

## Seeing what the scheduler will do

A preview shows what the scheduler would start next and why each other task waits, without starting anything: [scheduling](scheduling.md).

While any run is queued, running or waiting, the worker keeps a Windows PC from sleeping (`worker.keep_awake`, on by default).
