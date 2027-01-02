# Run lifecycle

What the framework does around a project's `steps()`: the run object, the start and the end, outcomes and outputs,
stops, the handoff note, long waits and follow-ups. How a run is started is in [run-start.md](run-start.md); what a
workflow declares is in [workflows.md](workflows.md).

## The run object

`Run` (`sdk/src/fact/sdk/run.py`) holds the framework's state of one run: its input, the attempts of each stage, the
default workspace, the last check results, the PR text, the PRs, the outputs and the stop state. `FactWorkflow.fact_run`
makes it on first use, so a workflow class needs no `__init__` and no `super().__init__()`.

Everything the framework does for a run is a component the run owns (`lifecycle`, `human`, `stops`, `tasks`, `agents`,
`asking`, `pull_requests`, `long_waits`, ...). Components reach each other through the run.

Workflow code reads no settings. The project's overrides of step limits, its `classify` paths and its workflow file's
stages travel in `RunInput`, filled by whoever starts the run.

Workflow code is replayed, so reading settings would let a configuration change alter a decision already taken. Limits
in the input also stay fixed for the run's whole life.

`Run.next_attempt(stage)` numbers the steps of each stage separately. Steps are unique by run, stage and attempt.

## The default workspace

The run's workspace is prepared the first time a step needs it. A project never passes a workspace to a step. A
[restart](scheduler.md#slots), or a person's start no pool has the harnesses for, holds no slot yet, so it waits for one
before the workspace is prepared.

1. `prepare_workspace` gives the checkout. Agent sessions saved before a long wait are put back in it.
2. Each repository's `setup` runs, before anything else touches the workspace. One that does not pass ends the run
   `needs_human` (`setup ended <outcome>: <summary>`).
3. A resumed task branch that its base moved past takes the base, its conflicts resolved in the set up workspace. Setup
   runs again only when that merge changed a file setup reads.

A workflow with `light_workspace` stops after the first step: nothing of the repositories is executed.

A step that needs the runner but no checkout (`Script(workspace=False)`) uses the run's workspace when there is one.
Otherwise the framework prepares it, with the checkout when a stage of the workflow will need one, else without
repositories.

Preparing the checkout up front in that case keeps one `prepare` step per run.

A framework session that reads only its context, such as the follow-ups' `dedupe`, gets the checkout without `setup`.

## Start and end

`@fact.sdk.workflow(name)` gives the class its Temporal run method, which runs the lifecycle
(`sdk/src/fact/sdk/lifecycle.py`). A project writes only `async def steps(self)`; a class that defines `run` is refused.

The run method is made on the decorated class itself, with `self` unannotated: Temporal requires it on the class and
reads an annotated `self` as an argument.

Why: [The framework owns the lifecycle, the project owns the
graph](../adr/2026-11-27-framework-owns-the-lifecycle-project-owns-the-graph.md).

The lifecycle runs in this order:

1. Record the run started, with the build id that runs it and its stage manifest, and report `run_started` to the task.
2. Run `steps()`.
3. File the follow-ups its agents left, on every end but a stop.
4. Write the handoff note, then record the outcome.
5. Report the end to the task and send the [run-end notification](#the-run-end-notification), if it has one. An end that
   holds the task is reported [before step 4 records the outcome](#what-the-end-says-to-the-task).
6. Tear the workspace down, when nothing is left on it.

Recording the start, the end, the outputs and the gates are activities that make no step row, and they are best effort.
They are bookkeeping a reviewer does not inspect, and an API outage must not fail a run that did its work.

A Temporal failure that escapes `steps()` files the follow-ups, ends the run `failed` (`the run failed: <cause>`) and is
raised again, so the workflow fails too. A project never catches `FailureError` or `ActivityError`.

### Workflow code errors

Any other exception `steps()` raises is an error of the workflow's code, such as a call of `fact.sdk` with an argument
it no longer has. Temporal would retry it for ever, so `run_steps` (`sdk/src/fact/sdk/workflow_errors.py`) ends the run
instead:

1. It locates the error: the innermost line of a `.fact/` file it passed through (`.fact/workflows/standard.py, line 41:
   TypeError: ...`), else the line that raised it.
2. It pauses the run's pool as a [runner configuration error](runner-pools.md#runner-configuration-errors) does, through
   the same activity and route, with the file and line.
3. The run ends `failed`, its `end` with the cause `code_error`. It sends no `run_failed`: the paused pool's problem is
   the one notification.

Such a run says nothing of its task, so `run_history_hold` passes over it: it neither counts toward the failure cap nor
stops the count. A new run takes the task on the project's next pool that can take it, which the same error would pause
in turn, or once a person resumed the pool.

A pause that cannot be written is tried again every 10 minutes, the run's slot given back, and the run ends only after
it. Ended uncounted with its pool open, its task would start again at once, for ever.

It is the project's error whatever file raised it: its own `.fact/`, a base or `stock`. One raised in a file of fact's
own also goes to fact's [error reports](observability.md).

Temporal's own exceptions (`TemporalError`: nondeterminism, a call the workflow sandbox refuses) still fail the workflow
task, which Temporal retries. So does an error the framework itself raises around `steps()`, which is a bug of fact.

The workspace goes only when the outcome is `succeeded` or `nothing_to_do` and every output is `pushed`. Any other end
leaves it on disk for a person, with three exceptions:

- A stop tears it down.
- A chat's workspace goes whatever the end.
- A dry run's goes once its result is kept.

A run on GitHub runners tears nothing down: its job is cancelled, and the machine goes with it.

## Outcomes

Outcomes are the same for every workflow (`RunOutcome`). What a run produced is its outputs, not its outcome.

| Outcome | When |
| --- | --- |
| `succeeded` | `steps()` returned and the run recorded an output |
| `nothing_to_do` | `steps()` returned and no output was recorded, or an agent said there was nothing to do and the only output is `tasks` |
| `failed` | a required step failed, the workflow's code raised an error, or a Temporal failure escaped `steps()` |
| `needs_human` | a required step needs a person, a loop ran out of attempts, or a person stopped the run instead of answering a question |
| `stopped` | a person stopped the run, a planning session paused, idled out, was discarded, was ended by End chat or was settled by an answer on its task or its gate, or a plan's commit ended the run at its gate |

`steps()` returns None, or a `RunResult` to end another way. A required step that does not pass raises `RunEnded`, which
the lifecycle turns into that end.

A `nothing_to_do` run takes the agent's reason as its summary: the `reason` of its answer, or the summary of a session
resumed after a person did what it asked. Follow-ups filed by such a run do not make it `succeeded`.

`RunResult.end` says which stage ended a `needs_human` run, at which attempt, under which limit, and why
(`out_of_attempts`, `timed_out`, `not_passed`). A run its workflow's code ended has one too (`code_error`). The
framework's loops fill it, and so does a folded step that ended the run by not passing, a `failed` run's too
(`fact.sdk.outcomes.folded_end`), which is how the UI knows to show that step. The run row stores it, and the held
task's card words its reason from it.

`RunResult` cuts its own summary to 2048 bytes, so a project never calls `limit_text`.

## What the end says to the task

The end closes the task, holds it for a person, or says nothing; the table of events is in
[task-sources.md](task-sources.md).

- Closed: a merged change set, a run whose only output is the tasks it filed, and `nothing_to_do`.
- Held: `needs_human`, `stopped`, and a change set left open or closed without merging.
- Nothing: `failed`, unless a gate is open, which [keeps the task
  held](gates-and-notifications.md#a-run-that-fails-with-a-gate-open). The scheduler starts the task again, until the
  failure cap holds it. A [workflow code error](#workflow-code-errors) counts toward no cap, and the paused pool holds
  the next start.

An end that holds or closes the task is reported before the run is recorded finished (`LifecycleSteps.end_run`); a
`failed` end says nothing, so it frees the task at once, but with a gate open it reports `failed_asking`, and the task
stays held. A run the API ends itself follows the same order (`fact.api.stopped_run.hold_and_stop`).

Why: recording the end frees the task, and the [scheduler](scheduler.md) fills the slot in the same request. The hold's
label, or the closed issue, must be there first. While its write is retried, the run is still in progress, keeping its
task and its slot. A write that fails for good (refused, or out of retries) still lets the run end, its task neither
held nor closed.

`nothing_to_do` closes the task because a ready task whose run finds nothing would otherwise start again at once.

A planning run's end never closes or holds the task it plans when it ends `stopped` or `nothing_to_do`, or when its
output is tasks.

## The run-end notification

The framework sends only what no workflow may forget:

- `failed` and `needs_human` send `run_failed`, except a [workflow code error](#workflow-code-errors) and a `failed` run
  with a gate open, whose question is the task's one item.
- A change set left `open` sends `prs_ready`, except an editing session's PR, whose person reviews it already.

Any other end sends nothing, whoever started the run: whether it is news is the workflow's to say, with `self.notify`
([Workflows](workflows.md#notifications)). A gate's chat (a run with `RunInput.plan_task`) sends none for any end and
reports none to its task: it ends with its gate.

A run a plan's commit stopped at its gate does not hold its task either
([Planning](planning.md#what-becomes-of-the-sessions-task)).

## Outputs

An output (`RunOutput`) is one thing the run produced: an `output_type`, a `key` unique in the run, a `state`, a URL,
its data, and `pushed`, which says its work is off the workspace. The change set is one, with state `open`, `merged` or
`closed`.

A step records an output with `record_output`. The run keeps them by key and sends only one that changed.

Tasks the run created, edited or closed, through a proposal or its follow-ups, are its `tasks` output, so such a run
ends `succeeded`. Each proposal written also records its tasks on the step that proposed them.

## Stopping a run

Stop (`POST /api/v1/runs/{id}/stop`) cancels the Temporal workflow with the person's reason. `StopSteps`
(`sdk/src/fact/sdk/stop.py`) handles the cancellation inside the workflow, which then completes normally with outcome
`stopped`.

Handling it there keeps the cleanup in one place every project workflow inherits, so a project needs no stop handling of
its own.

1. No new step starts: `Run.raise_if_stopped` refuses one. An activity the stop interrupts raises `CancelledError` from
   `Run.activity`, not the `ActivityError` a best-effort step logs and goes on from: Temporal delivers a stop once, so a
   run that took it for a failed teardown would wait at its gate for good.
2. A running agent or shell step is stopped at its next heartbeat. The workflow waits until the process has ended before
   it touches the workspace.
3. The interrupted step checkpoints: its commits are pushed, and what it left uncommitted goes as one `wip:` commit
   ([pushes.md](pushes.md)).
4. The handoff note is written, the workspace torn down, the task held, and the outcome recorded last.

The outcome is recorded last so that a run shown `stopped` already has its note and a free task branch: starting the
task again at once is safe.

A stop that arrives as `steps()` returns still ends the run `stopped`, unless the run succeeded with every output
pushed; then its real outcome stands. Once the end is under way, a later stop cannot skip its bookkeeping.

The remote branch and the PRs stay. The task's next run starts from the branch, reuses the open PRs and gets the note.

Stop with `force` ("Terminate at once") terminates the workflow instead. No workflow code runs, so the API holds the
task and records the end itself (a planning run's and a dry run's task is not held), and the run leaves no note.

The cancellation is handled by the worker version the run is pinned to. A run whose version no worker serves never ends
by a plain stop: it needs a forced one.

## Handoff note

Every recorded end leaves a note for the task's next run: text on the run's row, `runs.handoff_note`. A dry run leaves
none, since the task's next run is not its own.

The note says how the run ended and why, the last stage reached, the last commit pushed in each repository, its PRs, and
each agent step with its outcome and summary. It names a `wip:` commit of a step that did not pass as unfinished work to
check and build on.

The note is written once per run, before the end is recorded. It is best effort: one that fails to write changes nothing
of the run's end.

`write_handoff` saves it with `PATCH /api/v1/runs/{id}`, scrubbed as it is stored, and a retried write replaces the same
text. The note a lost run leaves its restart is saved in the transaction that records it stopped
(`fact.api.foreman.lost_runs`). The column is deferred and raises when read without being asked for, so no list of runs
loads it.

The next run's input carries the id of the run that left the note (`RunInput.handoff_run_id`) and never the text, which
stays out of Temporal's payloads. Its agent steps read the text from `GET /api/v1/runs/{id}/handoff-note`, which a
runner may call for its own project's runs.

The next work run gets the note of the task's latest finished work run, whatever its outcome and whatever chat ended
since (`latest_handoff` in `api/src/fact/api/run_start.py`). It gets none in these cases:

- That run left none: a forced stop, or a run whose end was recorded from Temporal.
- The task is a scheduled one: each of its runs is new work on a fresh branch.

An older run's note is never used instead, because it describes an older state of the branch.

A planning run reads the note of the task's last work run too, once that run ended
([the task's code](planning.md#the-tasks-code)).

Every agent session of the next run reads the note at the end of its task block
([agent-sessions.md](agent-sessions.md)).

## Long waits

A wait on a person may last weeks, so a run holds no slot and no workspace during one
(`sdk/src/fact/sdk/long_waits.py`). Long waits are an open gate, an agent's question and the wait for review. An
interactive session left idle or paused is none: its run ends
([idle and pause](interactive-sessions.md#idle-and-pause)). Waiting for CI is not one: it keeps both.

Before the wait, the run:

1. gives its slot back, so the project's next task may start;
2. checkpoints its branch (`before_wait`): what each clone holds uncommitted becomes one commit, `wip: <stage>
   #<attempt> before a wait, uncommitted work`, and is pushed ([Pushes](pushes.md));
3. saves the files of the agent session the wait is in, if any;
4. tears the workspace down.

A step limited to paths first gets back what it changed outside them, its other changes kept; a read-only step gets back
everything it changed. Neither is refused for it: the undo is logged on the checkpoint and in the workflow's log.

A push or a session save that fails is retried on workflow timers, the delay doubling from 1 minute up to 15, for an
hour: 8 tries. The run keeps its workspace meanwhile, and its status (`waiting`) says what it retries and why. The
timers and what was already saved are in Temporal's history, so a worker restart loses nothing.

Still failing after the hour, the run ends `failed`, its summary, and so its handoff note, naming what was not saved;
its workspace is left as it is. Uncommitted work the checkpoint could not commit (a merge in progress, a clone off its
task branch) ends it at once, as a retry would not change it. A push that ends a run anywhere still ends it here: a head
fact did not push, or a held secret (`needs_human`), or a file over GitHub's size limit (`failed`, at the first try; a
planning run's too, as its workspace cannot go).

The next step that needs a workspace asks for a slot, prepares a fresh workspace from the pushed branch, puts the saved
sessions back and runs setup again. It may land on another runner, and on another of the project's pools, unless it is
[kept to one](scheduler.md#a-run-kept-to-a-pool): the grant names it ([choosing the
pool](scheduler.md#choosing-the-pool)).

Sessions are saved even on a runner's own machine, where the files would survive, so a resume never depends on the
machine. A restore that fails is logged, and the resume then fails as for an unknown session.

A paused pool makes a run going on leave it the same way ([what a pause holds](runner-pools.md#what-a-pause-holds)):
before each step that needs the runner it enters this wait and asks for a slot again. So does a run whose machine is not
set up for its work, which paused the pool itself ([runner configuration
errors](runner-pools.md#runner-configuration-errors)).

The run asks for a slot through its run row (`wants_slot`) and waits for the `slot_granted` signal, which `start_next`
sends to the oldest such run before it starts any new task. The request is on the row and the grant in Temporal's
history, so both survive a worker restart. A light workspace gets its slot at once, past the cap, because a person is
waiting on it, except after a runner configuration error.

A slot release or request the API refuses is logged and the run goes on: its work matters more than the cap.

A gate holds no timer and no activity while it is open.

The wait for review holds no worker slot: each attempt of `wait_for_review` is one poll, which fails when it finds
nothing, and Temporal retries it 60 s later. The retry timer lives on the Temporal server; a workflow timer per poll
would pass Temporal's limit of 51,200 events within days.

`wait_for_answer` is the exception: one control activity stays open and polls the issue every 60 s.

A run's waits for review last at most 30 days together, then the run fails. One wait for an answer on an issue lasts 30
days, after which only fact's Inbox answers it.

## Follow-ups

Some agent answers leave work for later, in their `follow_ups`. The run keeps those of every passed session, and the
framework's `follow_ups` step files them once at the run's end, as one idea. Their `human_actions` are filed in the same
step, each as its own human task blocked by the run's task ([Planning](planning.md#human-actions)). A workflow needs no
code for it.

It runs on every end but a stop, a failed run included, so what an agent delivered is not lost with the run.

Filing never changes the run's end: a failure is a warning on the step. What was filed joins the run's `tasks` output.

A dry run files nothing; its follow-ups stay on the steps that answered them.

What a follow-up may hold, and how they are checked against the open tasks, is in [planning.md](planning.md).
