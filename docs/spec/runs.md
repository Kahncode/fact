# Runs

A run's life, whatever its workflow: how it is reached while it goes on, what survives a restart, checkpoints, long
waits, stopping, how it ends and what it leaves.

A run is one Temporal workflow execution for one task. A task has at most one active [work run](glossary.md#runs) and
one active planning run. A start is refused while it has an active run of the same sort, and neither holds back the
other: a person can talk about a task while it is worked on. Every run has one id, carried on every log line, event and
telemetry record.

## How a running workflow is reached

| What | Temporal primitive | Why |
| --- | --- | --- |
| Answering a gate | update | The sender gets an error back when the gate is no longer open |
| An instruction | signal | It interrupts nothing ([asking a person](asking-a-person.md)) |
| Status: stage, attempt, open gate, instructions queued or delivered | query | The UI reads it from the workflow itself |
| A GitHub event | signal | It wakes a wait, which then reads GitHub |

A gate is a wait with no timer. It can last weeks, costs nothing meanwhile and survives restarts.

## Surviving a restart

A run stays correct when a worker or a process restarts and a retry lands elsewhere.

- State lives in Temporal, the database, the artifact store or on disk (git's own state in the clone), never in process
  memory: no lock or registry keyed by run, and no assumption that a retry lands on the same process.
- Coordination uses heartbeats with timeouts, cancellation that waits for an activity to finish, idempotent activities
  that resume partial work, and the external system's own locks, such as git's `index.lock`.
- A cache in a process is fine only if losing it changes nothing but speed.

An in-process lock protects one process only, is lost on restart, and can itself stall a retry queued behind it.

A long wait is never one activity held for its whole length, so it takes no worker slot. Logs, transcripts and diffs
never travel through Temporal, whose payloads and histories are limited: they go to the artifact store and a reference
is passed.

## How a step ends

Every step ends with a typed outcome, and workflows branch on it, never on an agent's text.

| Outcome | When |
| --- | --- |
| `passed` | It did its work |
| `failed_checks` | A check it ran is red |
| `failed_error` | It errored, or was cancelled by anything but a person's Stop (a shutdown, a timeout, a pause, a reset); its log names the cause |
| `needs_human` | It needs a person |
| `stopped_by_monitor` | fact ended it at a limit: a shell step past its time, or an agent session the [guard](observability.md#the-guard-on-resuming) stopped resuming |
| `stopped` | A person's Stop ended it, and its log says so |

A step the harness's account refuses for its usage limit is recorded `failed_error`, but it is no failure: the step goes
on with another harness, or the run waits for the reset and resumes the same session ([runner
pools](runner-pools.md#a-refused-session-goes-on-elsewhere-or-waits)).

## Preparing the workspace

The workspace is prepared the first time a step needs it, once per run: asked again, the same one comes back, so a run's
branches and PRs never change. Each repository's `setup` runs before anything else touches it.

A task branch an earlier run pushed may hold unfinished, even broken commits. The prompts that write code say to build
on them rather than rewrite them.

### A resumed branch takes the base once set up

When a fresh workspace is prepared on a branch its base has moved past, the run:

1. sets the workspace up;
2. merges the base into the branch, with a session to resolve conflicts;
3. runs setup again, only when that merge changed a file setup reads: a manifest, a lockfile, `.fact/repo.yaml`, or a
   file its commands name.

A setup that does not pass, or a conflict left unresolved, ends the run `needs_human`. A new branch, or one its base has
not moved past, merges nothing.

Setup, prompts and checks are read from the clone, so a branch older than a fix to one of them repeats the bug the fix
removed. Setup comes first so that conflicts are resolved in a workspace that works, and so that a branch whose setup is
broken reaches a person at once instead of failing until the failure cap.

Options that were rejected:

- Reading setup from the default branch: it fixes setup alone, and a task that changes setup could not try its own.
- Merging the base before opening the PR whenever it moved: extra commits, pushes and CI rounds.
- Setting up twice on every merge: a minute lost when the merge changed no dependency.

## Checkpoints

A run's commits live on the remote task branch, never only in its workspace: a writing step ends with a push. Unpushed
commits would be the one part of a run that a new run could not recover.

- **Whatever the step's outcome**: passed, failed, blocked or stopped. A stop pushes the interrupted step's commits
  before its handoff note.
- **Only a push**: a plain fast-forward of each repository's task branch, never a force. It records no output and never
  opens or updates a PR, its text or its labels, so reviewers and classify see finished work.
- **Internal**: it is no stage of the run in any view. It shows only when it went wrong, on the step it follows: a
  warning there, and a tab with its log in that step's panel.
- **Its CI**: once the PR is open, each checkpoint starts its CI. A project's CI should cancel a PR's earlier runs on a
  new push, so that only the newest head costs anything.

### Uncommitted work

A checkpoint first commits what each clone holds uncommitted: tracked changes, and untracked files `.gitignore` does not
exclude. So a session that a limit, a crash or a timeout ends mid-work loses no edit, and no step inherits another's.

- A step that did not pass commits it as `wip: <stage> #<attempt> ended <outcome>, uncommitted work`. The handoff note
  names that commit, and the next run treats it as unfinished work to check and build on.
- A step that passed commits it as `wip: <stage> #<attempt> passed with uncommitted work`, with a warning on the step,
  since its prompt asked it to commit.
- A step limited to some paths, or read only, never does this: undoing what it may not change comes first.

### When the push fails

A failed push is retried, then logged on the checkpoint, and the run goes on.

A push GitHub refuses for a file over its size limit is not retried: no later push of that branch can pass. The run ends
`failed` at once, naming the file and its size, and the task's next run starts from the last pushed commit with the
handoff note. Why: going on only adds work that can never be pushed. fact does not rewrite the commits to take the file
out, as starting again does it with nothing new to get wrong.

A rejected push is different: the remote branch holds commits this run did not push, since fact never forces. It ends
the run `needs_human` ([reviews](reviews.md), A head fact did not push). So does a push refused for a secret it holds
([secrets](secrets.md)).

## Long waits

A run waiting on a person keeps no slot, no sandbox and no workspace. A gate, a question and a review are long waits.

Before the wait, the run:

1. commits what is left uncommitted as a `wip:` commit, and pushes its branch. A step limited to some paths first undoes
   what it changed outside them; a read-only step undoes everything;
2. saves the agent session's files to the artifact store, when the wait is inside a session;
3. gives back its slot and tears its sandbox and workspace down.

When the wait ends with work to do, the run asks for a slot, ahead of any new task ([scheduling](scheduling.md)). It
prepares a fresh workspace from the pushed branch and restores the session, so the agent keeps its context.

The pushed branch, the saved session and Temporal's state are all a run needs to resume without loss. So the answer may
come weeks later, and the run may resume on another machine of its pool.

A push or a session save that fails is retried with growing delays for an hour, and the run keeps its workspace
meanwhile. Still failing, the run ends `failed` and says what was not saved; [what it asked still waits for its
answer](asking-a-person.md#a-run-that-fails-while-it-asks). Why: a workspace cannot be kept for weeks, and work must not
be lost silently.

A run held by its pool's pause, its harness's or its project's budget waits the same way ([runner
pools](runner-pools.md)), and is [paused](#a-paused-run).

What the run waits on decides, and no setting does. Waiting for CI is not a long wait: it takes minutes, and a red CI
needs the workspace at once.

It stays one run and one Temporal workflow, which costs nothing while it waits. Only the hosted factory ends it early,
when its version stopped being current a day ago or an upgrade is breaking, and starts its task again
([upgrades](upgrades.md)).

An agent should rarely ask while it implements: a question there is a critical exit.

## A paused run

A run is **paused** when it stopped going on and only capacity coming back makes it go on, with nothing asked of a
person about the run itself. It reads Paused everywhere, with what paused it and until when:

- **It asks for a slot and no pool it may take can give one**, because each is paused, [for this
  run](runner-pools.md#a-paused-harness-and-the-run) or for all, or has no runner connected. A [daily
  budget](runner-pools.md#budgets) spent is one cause of such a pause. A pool that has no runner, never joined ones
  included, does not hide another's pause: the pause is what the run says. With no pool paused, it says that no runner
  is connected.
- **The machine holding its workspace is disconnected**: its runner was not seen for 2 minutes, as Settings counts it.
  It says "runner liquid is disconnected".

A pause of its pool does not make a run paused at once. Its step goes on to its end and the run reads Running until
then; it reads Paused once it stopped before its next step and gave its slot back.

Not paused: a run waiting only for a free slot of a pool that is not paused, which reads as before, and a run waiting on
a person, a review or CI, which reads as that wait. Once answered, such a run is paused if it cannot get its slot back.

Paused is worked out from the run's slot request, the pauses, the budget and the runners' heartbeats, never set on the
run. Why: the cause changes while the run waits (a pool resumed, another joined), and a stored word would go stale.

Why a word of its own: while they were shown as running, nobody could tell whether a pause had taken effect, or that a
run would not move for a day.

**When a machine goes away during a step**, Temporal ends the attempt after 2 minutes without a heartbeat. The run stays
on that machine, which has its workspace, however long it is away. When it is back, an agent session resumes where it
was, at most once, and a check or a script starts again from its beginning. Only what is shown says Paused: nothing is
stopped, moved or given back.

## Stopping a run

A person stops a run with a reason. No new step starts, the running one is interrupted and checkpointed, the handoff
note is written, the workspace goes, and the run is recorded `stopped` last.

Runs are stopped and tasks are dropped. A stopped run is never restarted: starting its task again makes a new run on the
newest version.

The remote branches and the PRs stay. The run's own version handles the stop, so a run no worker serves cannot stop this
way.

## Handoff note

Every end leaves a note for the task's next run: how the run ended and why, the last stage it reached, the last commit
pushed in each repository, its PRs, and a summary of each agent step.

The next run starts from the same branches, reuses the open PRs, and its agents read the note with the task. A work run
gets the note of the task's latest finished work run, whatever its outcome, never a chat's: it reads the chat in the
task's conversation. A planning run that resumes a draft gets the note of the run that left it.

The note is text on the run's row, as the instructions a step received are on the step's, never a file. It is part of
the run's history, so it stays when the run's files are deleted. The next run is given a reference to it, never the
text, which stays out of Temporal's payloads.

A note that fails to write never changes how the run ended.

## Outcomes

A run's outcome is generic, the same for every workflow. What it produced is its outputs.

| Outcome | When |
| --- | --- |
| `succeeded` | It produced something |
| `nothing_to_do` | It found nothing to do |
| `failed` | A step failed |
| `needs_human` | It cannot go on without a person |
| `stopped` | A person stopped it |

### Nothing to do

Nothing in the repositories needs changing: the work is already there, or a person did it at a gate. The run ends
`nothing_to_do` with the agent's reason as its summary, even when it filed follow-ups.

It closes the task as completed, with the run and its reason in a comment, and takes `fact:needs-human` off. A scheduled
task keeps its schedule and is never closed.

It sends a warning, so a person who disagrees reopens the issue. The issue is still `fact:ready`, and the next run gets
the handoff note.

### Ends that hold the task

`stopped`, `needs_human`, and `succeeded` with a change set still open or closed unmerged hold the task until a person
acts. An AI edit that opened its PR is the exception: it holds nothing, as its [chat](ui-chats.md#once-the-pr-is-open)
waits for the person. A `failed` run is tried again, up to a cap ([scheduling](scheduling.md)), but one that failed with
a question open waits for [its answer](asking-a-person.md#a-run-that-fails-while-it-asks) first.

The run records which stage ended it and how, so the held task's card can say so.

## Outputs

Steps record what they produced as typed outputs: a change set (`open`, `merged` or `closed`), tasks created in the
tracker, a deployment and its URL. A run that found nothing to do has none, or only the tasks of its follow-ups.

A run files its follow-ups on every end but a stop, so a design that only left one ends `succeeded`
([planning](planning.md)).

## What happens to the workspace

The workspace goes when the run ends `succeeded` or `nothing_to_do` with every output pushed, and when it is stopped.
After any other end it stays on disk for a person, and nothing removes it by itself.
