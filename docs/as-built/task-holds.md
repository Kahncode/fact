# Task holds

Why a ready task does not start, what puts and lifts the `fact:needs-human` hold, which issue text is trusted, and what
a person can do: release, instruct the next run, or drop the task.

## Holds

A hold is the reason a ready task waits. It is shown, never hidden: the preview, the Tasks page and the task's own page
name it.

| Hold | Why | Ends when |
| --- | --- | --- |
| `paused` | its project is paused | the project is resumed |
| `budget` | its project spent its [daily budget](runner-pools.md#daily-budget) | 00:00 UTC, or an admin's Lift for today |
| `factory` | a factory problem refuses its project, such as a `fact` range only a newer fact satisfies | the factory is fixed; Home shows it |
| `incompatible` | its project's `fact` range excludes this version, or its settings cannot be read | the project changes it |
| `needs_human` | it carries `fact:needs-human` | a person releases it, or a routing hold's cause is fixed |
| `parent` | an ancestor is not marked ready | the ancestor is |
| `dependency` | a dependency is not done, or a [hidden link](task-mirror.md#hidden-links) stands for one | it is, or the link is gone or readable |
| `chat_open` | a [chat is open on it](#a-chat-open-on-a-ready-task) | the chat is committed, answered, ended or discarded, or a person starts the task |
| `failure_cap` | its last runs failed | a person starts it, or releases it |
| `pool_paused`, `runners`, `cap` | its [runner pool](runner-pools.md) takes no new run, or [every harness](runner-pools.md#a-paused-harness) one of its sessions can use there is paused | the pool does again |
| `harness` | no runner pool of its project [has the harnesses its run needs](scheduler.md#which-harnesses-a-run-needs); the reason names the missing one | a pool has it, on every connected machine |
| `halted` | the whole factory is [halted](runner-pools.md#halting-the-factory) | a factory admin releases it |

A project's hold is read before the task's own. The page shows both, so a paused project does not hide what its task
waits for.

An incompatible project and the halt refuse every start.

## Run now

`fact.api.run_now_rule` is the one rule saying why a person may not start a task by hand, and its words. `POST /runs`
answers 409 with them, and every task's answer carries them as `run_now_refusal` (null: it may), so the web shows Run
now from it and keeps no rule of its own. A list decides it from the rows it already read.

It refuses a task that is closed, a planning session's, a gate's chat, a chat on results or a person's, held
(`fact:needs-human`), an idea or otherwise not marked ready (issues only: a scheduled task starts whether due or not, on
or off), whose text is not trusted, under an ancestor not ready or waiting on a dependency or a [hidden
link](task-mirror.md#hidden-links), or with an active work run. A task at the failure cap whose label a person removed,
one with a chat open and one in a paused project are not refused.

`override_deps` skips the ancestor and the dependencies. Plan and Chat are refused neither for a hold nor for an idea.
The factory's own starts (the scheduler, restarts, dry, scoring and benchmark runs) and Run on a task have their own
refusals: `start_task` applies this rule's hold, idea and ready checks only with `run_now`, which `POST /runs` sets
unless the body is a scheduled start or a restart.

Why the API's own trust check still runs: the answer reads the mirror's verdict, the start reads GitHub's history again.

## The label is the hold

A task that carries `fact:needs-human` is never started by the scheduler, whoever put the label there. The label is on
the issue, or on an internal task's row. It is visible on GitHub and in the preview, where a hold kept only in fact's
database would leave the issue looking ready.

Adding the hold never removes `fact:ready`. `fact.core.tasks.events.hold` adds the label and comments why, and how to
release it.

### What holds a task

- A run that ends `stopped` or `needs_human`, or `succeeded` with its change set still open or closed without merging.
- The run that reaches the [failure cap](#failure-cap).
- A [routing failure](#routing-holds) of a scheduled start.
- Text that is [not trusted](#only-trusted-text-runs).
- A parent or dependency in a repository no project syncs, or a [hidden link](task-mirror.md#hidden-links).
- An open gate, until it is answered, also once its run
  [failed](gates-and-notifications.md#a-run-that-fails-with-a-gate-open).
- A person, or a planning session, that puts the label on.

A run that ends `nothing_to_do`, or whose work was the tasks it filed, holds nothing: it [closes its
task](task-sources.md#what-a-run-reports). The warning it leaves lets a person who disagrees reopen the issue. A
planning run's stop holds nothing either, and neither does a chat that ends with its [`.fact/`
PR](planning.md#a-fact-change) open: the person who asked for the PR reviews it already, and its merge or close closes
the task. The sweep adds no `task_held` for it, since the task carries no label.

### One notification per hold

A hold by a run's end sends one `task_held`, keyed by the run. A `stopped` run sends none: a person ended it and knows.

A task held without a run gets one run-less `task_held` when the mirror first sees it held, and each sync pass adds a
missing one. A task with an open `task_held`, the open question of a run that failed, a run in progress, or a latest run
that a person stopped gets none.

It is resolved when the label goes, the issue closes or a new run starts, but a planning run: a chat never releases a
hold. A chat's open planning run counts as no run in progress, and a stopped one as no stop. See [gates and
notifications](gates-and-notifications.md).

A [human task](#human-tasks) gets its run-less `task_held` only once it is due, never when the mirror first sees it.

### Release

**Done** and **Reschedule** on the Needs you card both call `POST /projects/{project}/tasks/{key}/release`. It removes
the label and, for an issue, [writes it through to the mirror](task-mirror.md#hydrating-one-task), so the release shows
even when GitHub fails to be read back. Removing the label on GitHub does the same. On a [human task](#human-tasks),
Done closes it instead.

A release settles the task's open chat first, from the card or from the chat, which can propose Done or Reschedule
itself ([Planning](planning.md#how-a-chat-on-a-task-ends-with-an-answer)). A plan committed in the chat can release the
hold too, when its task goes on or waits for the tasks created ([what becomes of the session's
task](planning.md#what-becomes-of-the-sessions-task)).

A person's start never removes the label: a hold is answered on its card. Run now is refused on a held task, in the UI
and the API alike ([Run now](#run-now)). Run on a task of an experiment may still start one, and leaves the label.
fact's own restart of a run removes it, as the run's stop added it: an upgrade's restart needs no person. A planning
run's start (Plan, Chat, a message that resumes a draft) does not resolve the task's `task_held` or `run_failed`
(`fact.api.notification_resolve.run_created`): the held card stays in the Inbox while the chat goes, its Chat reading
Open chat, and a paused or discarded chat leaves the task held.

Why: talking about a task does not do what it asks. A hold the chat released left nothing in the Inbox once the person
walked away, and let the scheduler start a task nobody had answered ([planning
sessions](../spec/planning-sessions.md#starting)).

The task's state stays `Needs you`, never `Planning`, while that run goes (`web/src/lib/task-status.ts`). Its detail
line says a chat is open on it only while that chat is open, the planning run going or holding a draft
(`TaskRun.chat_open`, `fact.api.task_chat_runs`); once it is discarded, committed or left with no message, the line says
what held the task before the chat, from its newest run that is not a chat's (`TaskOut.last_work_run`).

## A chat open on a ready task

A ready task whose chat has a message and is not settled waits: hold `chat_open` (`fact.api.open_chats`). Its last
planning run did not succeed, whatever work run followed it, a message of the conversation was said in it
(`task_messages.run_id`), and its `proposal` is not settled (`discarded`, `ended` by End chat, or `answered` by an
answer on the task): its planning run is open, or it holds a
draft, paused or not. A committed, answered, ended or discarded chat, or a planning run with no message yet, holds
nothing. A chat opened while a run of the task went holds it too, once that run failed.

The scheduler applies it after the run history (`fact.api.candidates`), when nothing else holds the task itself, and
`scheduler_refusal` refuses a scheduled start with it. Run now is never refused by it. The task's detail line reads "a
chat is open on it" and links the chat; the Queue groups it under Chat open.

A draft never expires, so a forgotten chat would hold its task for good. 24 hours after the chat's last message, the
sync's sweep sends one `chat_open` (`fact.api.chat_open_notifications`), whose card has Open chat and Discard chat
([gates and notifications](gates-and-notifications.md#chat_open)).

No run end removes a hold but `merged`, `completed` and `nothing_to_do`, which close the task.

## Human tasks

A human task is an issue labeled `type:human`, with `fact:needs-human`: a step only a person can take
([planning](../spec/planning.md#human-tasks)). `HUMAN_TYPE` is in `fact.core.types`, `HUMAN_LABEL` and `is_human_task`
in `fact.core.tasks.github_fields`, and Sync labels creates the label.

It is never ready, whatever else it carries, `fact:ready` included: `fact.api.mirror.compute.is_marked_ready` says no,
so the scheduler never offers it. Mark ready and the sidebar's Ready field refuse it (409), and so does every start but
Chat's (`fact.api.run_start_find.task_to_start`, 409). The sidebar shows its Ready switch off and disabled, with the
reason. The Type field leaves `type:human` alone, as it does `type:epic`.

It is due once everything it depends on is closed, no [link is hidden](task-mirror.md#hidden-links) and every ancestor
is ready (`compute.human_waits`). A dependency closed without completing counts too, so the person decides whether the
task still makes sense. Until then its state is `planned`, with what it waits on in `blocked_by`
(`fact.core.tasks.views.open_state`'s `human_waits`), and it has no `task_held`.

`fact.api.human_tasks.notify_due` sends its one `task_held` once it is due. It runs after each hydrate
(`fact.api.mirror_writes.hydrate`) and each batch of the to-read list, over the rows its
[save](task-mirror.md#saving-issues) read, every one the change can move with the ancestors and dependencies its rules
read, so a write-through closing its last blocker brings it in at once, and in each sync pass's sweep, which reads the
held tasks, their ancestors and their dependencies, never the whole mirror. `held_notifications.notify_held` sends none
for a human task unless `notify_due` asks. A dependency closed without completing is named in the body.

Why only once due: asking earlier asks for something the person cannot do yet.

Done (`POST .../release`) on a human task closes the issue as completed through the task source
(`project_task_ready._done_human`), then writes it through to the mirror. The write-through resolves its `task_held` and
fills the project's pools, so a ready task it blocked becomes a candidate. Instructions are refused (422): no run
follows. Drop closes it as not planned, held or not.

The Needs you card of a human task is `HumanTaskCard` (`web/src/components/needs-you/human-task.tsx`), with Done, Drop
and Chat, and no Reschedule or instructions field. The held card reads the task from the query cache, which the inbox's
item and the task page fill, and never fetches it itself. The task page shows no Run now for it.

## Failure cap

A task whose runs fail is started again, until `concurrency.max_failed_runs` (3) failed in a row. Only `failed` is
retried: it is often transient, such as an infrastructure error or a flaky check. Every other end needs a person, and a
retry would repeat or undo their decision.

The count goes back from the newest work run: a chat neither counts nor stops it. It stops at a run that did not fail,
and at the newest run a person started, which is itself counted. Run now is therefore the reset, on a task that is not
[held](#run-now); a [restart](scheduler.md#slots) is the factory's start and resets nothing. A start that never
reached Temporal does not count, and a run a [workflow code error](run-lifecycle.md#workflow-code-errors) ended is
passed over: its failure says nothing of the task.

The run that reaches the cap holds the task once: the label, a comment, the label on the mirror row, and a `task_held`
on that run. The notification is the record that the streak was held, so nothing else needs to be stored. A last run
that failed with a gate open counts as held by its question, and the cap writes nothing: answering it, or removing the
label, releases the streak (`fact.api.failure_cap.held_runs`).

A person who removes the label releases the streak, and the scheduler tries the task again until its next failure, which
holds it again.

If holding fails (GitHub down, the project's settings unreadable), the failure is logged and the cap still keeps the
task from starting. The foreman's next pass over the project writes the missing hold (`fact.api.missed_holds`), and each
pass after it until one succeeds. Why: a task at the cap with no hold has no Needs you card, so nobody is told and
Reschedule is nowhere.

## Only trusted text runs

An issue's text becomes an agent's prompt, so an issue runs only when maintainers stand behind it. It is trusted when
all of these are maintainers of the task repository or the App's own bot user:

- its author;
- whoever applied its latest `fact:ready`;
- everyone who changed its title or body after that.

An issue never marked ready, which only [Run on a task](experiments-and-benchmarks.md#run-on-a-task) starts, is trusted
when its author and everyone who ever changed its title or body are. When its label and rename events are too many to
read whole, it is not. Why every change: no maintainer's label stands behind the text.

A maintainer has write, maintain or admin access. The answer is cached per process for 5 minutes. Any other bot is not
trusted, and an edit history too long to read whole counts as untrusted.

The rules are in `core/src/fact/core/tasks/issue_trust.py`.

### When it is judged

Every read of an open `fact:ready` issue into the mirror (a hydrate, the [to-read
list](task-mirror.md#the-to-read-list), the comparison) judges it and stores the outcome on its row. An untrusted issue
is never offered, and shows as ready but held, with who and how.

Every start but a planning session's reads the history again from GitHub and refuses an untrusted issue (409). A
planning session is exempt because a member reviews what it does.

A failed permission lookup decides nothing: no start (502) and no hold. Nor does a `fact:ready` issue whose label event
GitHub does not show yet, since GitHub fills the history after the issue. Each sync pass reads the undecided ones again.

### The hold

A sync pass holds an untrusted issue with a comment naming who and how. It does so once for each person and cause, and
never while a run of it is in progress. The record is cleared once the issue is trusted, so a later untrusted change is
held again.

To release it, a maintainer reads the text, then applies `fact:ready` again or edits the text, which makes it theirs,
and removes `fact:needs-human`.

## Routing holds

A scheduled start whose project's `route` hook gives no workflow makes no run. It holds the task with the error, and the
scheduler goes on with its next candidate (`api/src/fact/api/routing_holds.py`).

The hold is made once per error message. The mirror row keeps the error and the build id of the version that answered,
so the same failure adds no second comment or notification.

Fixing the hook releases it. Each time a version of the project becomes current, its worker tells the API that version's
build id. Every routing hold another version answered, or none answered, is released, and the pool is filled.

When GitHub or the configuration refuses one release, that task stays held, with a `route_release_failed` warning in the
log, and the others are still released. It is tried again the next time a version becomes current.

The build ids are compared so that a restart making the same failing version current again does not release a hold it
would only take again. The worker has to say so because the API does not see config versions.

A person can release it too: the task is routed again at once. A person's own start that fails to route holds nothing
([run start](run-start.md#when-routing-fails)).

## Instructions for the next run

A person can say something to the task's next run when they release it, start it with Run now or answer [the question of
a run that failed](gates-and-notifications.md#a-run-that-fails-with-a-gate-open)
(`api/src/fact/api/run_instructions.py`).

The text is stored pending, with its author and time, in the release's transaction or in the one that inserts the run's
row, so a start refused because the task already has a run stores nothing. Blank text stores nothing. What the person
writes is refused (422) over the limit of a gate's note, never cut; a failed run's question, stored whole with its
answer, does not count toward it.

The author is the person's GitHub login, `factory admin` for an email sign-in without one, or `you` locally: never an
email address, which a public project would show.

The same text from the same author is kept once while pending. A Run now that failed leaves its text pending, so
starting again does not give it twice.

Every start passes the task's pending instructions to the run, oldest first: the scheduler's, Run now's, Plan's or a
restart's. They are marked taken, and added to the task's conversation, only once Temporal took the run. A failed start
takes none.

A benchmark run takes none. How a session receives them is in [agent sessions](agent-sessions.md).

## Drop

Drop closes a task a person will not do: `POST /projects/{project}/tasks/{key}/drop`, with an optional note of at most
4,000 characters (longer is refused).

It reads the task afresh and accepts only an open idea, planned or ready task. It refuses (409, saying why):

| Task | Instead |
| --- | --- |
| with a run going, or a chat going (but from its chat, below) | stop the run first, or pause, end or discard the chat |
| held for a person, but a [human task](#human-tasks) or from its chat | Done or Reschedule |
| whose change set is open | close or merge the PR on GitHub |
| closed | nothing to do |
| scheduled | switch it off |
| of a planning session or a chat on results | discard the session or the chat |

The task's chat can answer with Drop (`chat` in the body): the task's hold and the chat's planning run then refuse
nothing. Dropping settles the task's open chat first, wherever it is asked
([Planning](planning.md#how-a-chat-on-a-task-ends-with-an-answer)).

An issue gets one comment, "Dropped by `<author>` from fact." and the note, then is closed as not planned. Its labels
stay. It is closed in the mirror before the answer. A task fact created is closed as `dropped`, its note only logged.

Dropping resolves the task's `task_filed` notification. The tasks it blocks and its sub-issues are left as they are.
