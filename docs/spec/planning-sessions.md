# Planning sessions

A planning session is the conversation in which a person and the planning agent turn an idea or a task into a plan. This
page covers starting one, what it costs in compute, what it keeps between runs, and the one commit that writes it. What
a plan must contain is in [Planning](planning.md), and the screen is in [Chats](ui-chats.md).

## The planner

A planning session is a planning run built on the *interactive session*: a durable, resumable conversation between a
person and an agent working in a run's workspace. It is the one session of every chat, whatever it was opened on.

Why one primitive: every feature that waits on the planner needs the same thing, so it is built once.

An interactive session runs on its run's runner pool, which is always its project's: fact runs no session on compute of
its own ([fact never computes for a project](../adr/2026-12-23-fact-never-computes-for-a-project.md)).

The person talks to the planner in the web UI, never through a comment on the issue: that entry point is a risk. A
mention of the App during a planning run gets a reply pointing to the planning view.

### Starting

**Every button that opens a chat has a default message, and the click sends it.** It shows in the conversation as the
person's own, so they see what the agent was asked, and it is the first turn's prompt. There is one way to start, for
every chat:

| Button | Its default message |
| --- | --- |
| **Chat** on a gate | "Help me answer this." |
| **Chat** on a held task | "Why is this held, and what should I do?" |
| **Plan** on a task or an idea | "Plan this task." |
| **Fix** on a [red default branch](project-problems.md) | "Plan a fix for these failed checks.", with the checks |
| **Fix** on any other [project problem](project-problems.md) | "Fix this error.", with [the error](project-problems.md#workflow-code-errors) |
| **AI edit** | "What is out of date in `.fact/`?" |
| **New experiment**, **New scorer** | "Help me set up an experiment.", "Help me write a scorer.": the agent asks what it should try or judge |
| **Ship**, **Drop** on an [experiment](experiments.md#decided-by-a-person), and **Try on live runs** on a [comparison](benchmarks.md#comparisons) | "Ship this variant.", "Drop this experiment." or "Try this variant on live runs.", with its report |
| A [workflow's notification](workflow-sdk.md#a-workflow-tells-a-person) that offers a chat, such as **Plan** on a report's | The one its workflow gives |
| **New chat** | None |

Text the person had typed in the card's answer field is sent in place of the default.

**A new chat waits for the person**, since it is about nothing yet. Leaving it before a message changes nothing and
leaves nothing in the history.

**Only the click sends.** A page opened by its link or reached after a discard starts nothing: its default message is in
the field, editable, and the person presses Send.

**A message sent before the agent's first reply goes into its first turn**, after the default one. While the session
gets ready, both are that turn's prompt. Once the turn is running, it starts over with both. The person gets one reply,
to all they wrote, never a general one first.

Why send with the click and not only fill the field: a person who clicks Chat on a question wants help with that
question, and had to type "what should I do here?" to get it. Filling the field would still ask for a second click each
time. A click made only to look costs one turn, which is cheap beside that. The start with the click was dropped once
because the person's own message waited behind a first turn that guessed; joining the message to that turn removes the
wait.

**The workspace is prepared before it is needed**: the shared container, the folder with its clone, and the agent
process. In a new chat, or a draft, that starts at the first keystroke, since the Chats tab opens a draft by itself. The
first message then takes the prepared session.

- It is best effort. With no free runner, or on a pool that cannot prepare ahead (`github`), the first message prepares
  the session itself.
- It takes no slot and no model call, and records nothing.
- One not taken within 5 minutes is removed. A person has one at a time per project: opening another chat replaces it.

Why: preparing took 14 s and starting the agent 8 s more in the first hosted sessions, all of it after Send, when the
person is watching.

In a new chat, the first message creates the session's internal task, `fact:<project>/plan-<n>`, never in the tracker
and with the message as its body, and starts its planning run.

On a task (an issue, an idea, a planned or held task), the start is a planning run on that task. That run is the task's
planning session, and the task shows `planning` while it is open, unless it is held or a work run of it goes.

**A chat never releases a hold**, neither by starting nor by a message. A held task stays held, and in the Inbox, until
the person answers it or the chat's outcome settles it.

Why: talking about a task does not do what it asks. A hold released by the chat left nothing in the Inbox when the
person walked away from it, and let the scheduler start a task nobody had answered for.

**A chat never waits for the task's work, and the work never waits for a running chat**, but for [the scheduler's own
start](#the-scheduler-leaves-the-task-alone). A chat starts, resumes and takes messages while a run works on the task,
and Run now starts a run while a chat is open. A task has one chat at a time.

A chat started while a run goes is told of that run and where it is. What the run should do differently goes to that run
as an [instruction](asking-a-person.md#instructions), and the agent says so: the chat itself changes nothing of the run.

Why: the two work on branches of their own, so nothing can collide. One run of any sort at a time refused a person's
question about a task for as long as it was worked on, often a minute after their own commit had started it.

A planning run starts and resumes past its pool's cap, as AI edit and a gate's chat do, since a person waits on it. This
is fine on a machine of one's own; at a larger scale planning needs pools that start compute on demand.

### Messages

A person is never left wondering whether the session heard them.

Their message shows in the conversation the moment they send it, pending until the session takes it. A refused one is
removed and its reason shown.

A running turn shows at once and counts its seconds. It names only a real wait: for a slot, for the workspace, for a
draft being restored ([Chats](ui-chats.md#what-a-person-always-knows)).

The reply ends the turn. The checkpoint after it runs in the background: the person reads, types and sends meanwhile. It
sends only what the turn changed, and a turn that changed nothing saves and checks nothing. Any check it runs uses the
fact version installed on the runner, never one downloaded for the turn.

A message sent while a turn or its checkpoint runs is queued, not refused. It is shown as queued with Cancel, and sent
as the next turn as soon as the checkpoint ends.

At most one message is queued: a second replaces it, and the person is told. It is held as workflow state, so it
survives a worker restart.

Commit plan and Pause are refused while a turn or its checkpoint runs. Interrupting a running turn is not offered; only
a first turn that has not replied yet [starts over](#starting) with the person's message.

### What the agent does with a message

The agent answers what the person asked. It goes through its planning routine (reading up,
[questions](#what-the-agent-asks), a proposal) when they want a plan, as Plan's default message says, and changes no
file and proposes no task before that.

Why: a person who opens a chat on a task often has one question about it, and a plan they did not ask for buries the
answer.

### What the agent asks

In every chat (planning, AI edit, a gate's or a held task's), the agent asks its questions as a part of its structured
answer, beside its reply, never as text in it. A question has:

- its text;
- 2 to 4 options, each a short label with a line on what it means; none for an open question;
- the option the agent recommends, when it is a decision; none when it asks for a fact;
- whether several options can be chosen.

A turn may ask several. The person answers them [on the composer](ui-chats.md#questions), and the answers go back as one
message, each beside its question. An answer in their own words is always possible, and a question they skip stays open.

A turn asks or proposes, never both: with a question open, the agent does not say its plan is complete and proposes no
answer.

Why in the answer and not with the harness's own question tool: it works the same on every harness and survives a
restart, and the turn ends, so no session waits for the person. Why not as text: the page guessed the questions from
their numbers, and could only offer "yes".

### Skills

A person can start a session, or any message in it, with one of the repository's skills: `/<name>` and its arguments
([Commands](harnesses.md#commands)).

The skill is a way of working inside the planner's rules, which win wherever the two disagree. A skill that says to push
to the default branch, switch branches or write issues is followed up to that point: the spec edits stay on the work
branch, the tasks go into the proposal, and the planner says so in its reply.

Why: Commit plan is the only way anything lands, and the agent holds no token to do otherwise. Without the rule the
skill would only fail there.

`/compact` changes neither the proposal nor whether the plan is complete, so Commit plan stays as it was.

## Interactive sessions resume fast

A person waits on every turn, and planning only reads the code, so resuming must cost seconds.

Three targets, measured as acceptance criteria:

- the person's message and the live turn show within 100 ms of Send, whatever the runner does;
- a warm turn adds about 2 s to the model's time, before and after it together;
- a cold start or resume reaches its first token within 10 s, and within 5 s on a prepared session.

**The workspace is light.** Every repository of the project is checked out from the runner's repository cache: a fetch
and a local clone sharing its objects, never a fresh clone from GitHub. No setup command runs and nothing of the
repositories is executed.

Why a clone and not a worktree: on `docker`, runs sharing the cache would take over each other's worktree registrations.

On the `docker` pool the sandbox is fact's [stock image](sandboxes.md#the-stock-image), not the project's own.

The agent reads, searches, edits files, runs git and calls [fact's API](chat-access.md), and nothing else.

## Light sessions share a sandbox per pool, and nothing waits on disk

On `docker`, the runner keeps one long-lived container of the stock image per project pool. It holds every chat of that
pool (planning, AI edit and a gate's chat), each a folder of its own with its own clone and its own agent process.

On `local`, each session is such a folder on the runner's disk, with no container.

Why: a container per chat costs seconds and memory per session, and a chat nobody returns to must cost nothing.

Sessions of one project can read and write each other's folders. This is accepted: they are the same project's, run for
its members, and their agents only read, search, edit, run git and call fact's API as their person. It is the one
exception to [sandboxes sharing nothing writable](sandboxes.md).

Projects never share a container, and the repository cache stays read-only.

A run holds its slot and workspace only while the person works: during a turn, and for `interactive.idle_stop` (30
minutes) after its last reply. Then the run ends and the session lives on as its [draft](#drafts).

Nothing of a session stays on disk once its run ends, whatever ended it: an idle stop, Pause, a commit, a discard or a
failure. The end:

1. checkpoints the work branch;
2. saves the agent's session file to the artifact store;
3. ends the session's agent process;
4. deletes its folder.

The shared container stops once no session used it for `interactive.idle_stop`. A runner that starts removes the folders
of runs that already ended, and `fact cleanup` removes anything left.

A session left alone for any time is revived from what lives off the machine: its work branch, its `proposal` output,
its conversation and its saved session file.

The saved session file is deleted 30 days after the run that saved it ended ([retention](observability.md#retention)). A
session revived later opens a new agent session from the rest.

## Spec and backlog edits stay in the session until its commit

The agent edits the spec in its workspace, but nothing reaches the default branch or the tracker before **Commit plan**.

The session's work branch is its own, started from the default branch, and never the branch of the task it talks about.
Each checkpoint pushes it. A workspace torn down loses nothing, and a resumed session continues from the branch.

Why its own: a task a run worked on has that run's code on its branch, and a plan landed from there would carry the code
with it.

The work branch is never rewritten, and fact never force-pushes.

## Proposal and commit

Every reply may carry the current *proposal*, which with the spec changes in the work branch is the whole of what the
session will write. It holds:

- the tasks to create: any number, with or without a parent and dependencies, each with its body, acceptance criteria,
  labels and priority;
- the edits to existing tasks;
- [the tasks to close](#closing-tasks), each with its reason;
- each task's mark, planned or ready, by how complete its plan is;
- [what becomes of the session's own task](#a-plan) when it is a tracker task;
- the subject of the commit that lands the spec: one line, a conventional commit subject saying what was decided, never
  only a task key;
- the commit's body: the decisions, one line each.

A proposal with spec changes and no subject is not complete: the planner is asked for it by itself, and Commit plan
stays off until it is there. There is no default subject. Why: the default named only the session's key, which told a
reader of the history nothing.

The planner follows the [sizing rules](planning.md#breaking-work-down); nothing else about the shape of a breakdown is
enforced.

The proposal is stored on the run as its `proposal` output after every turn and after every edit by the person. It is in
the database, so a session whose run stopped reopens exactly where it stopped.

The planner says in its answer whether the plan is complete. **Commit plan** is enabled only then, and any new message
from the person clears it.

### Commit plan

Commit plan is one operation, in this order:

1. It lands the spec changes, below.
2. It writes the tasks through the [task source](task-tracker.md), parents first, with their
   [status](task-tracker.md#issue-status). This is a control activity, idempotent by a marker.
3. It ends the session: the run ends `succeeded` with the `tasks` output. A session task is closed as completed and
   points at the tasks it created.

A commit that fails is retried by pressing it again.

Nothing else writes what a session proposes, in a project's own chat workflow too: there is no action that writes a part
of it while the conversation goes on. A chat does not have to commit: one that led to nothing to write [ends](#end-chat)
without it.

Why one commit: writing in the middle of a session could leave half a plan in the tracker, and nothing a person has not
agreed to may land.

A proposal that leaves the session's idea an idea is refused.

A proposal that edits a *started* task is refused too, before anything lands, naming each one. A task is started once a
run that is not a planning run was started on it, whatever became of that run. The agent works from the text it was
given at the start, so an edit would not reach it and would leave the issue saying something other than what is being
built. New or different work is a new task; a correction goes to the run as an
[instruction](asking-a-person.md#instructions), or the person stops it.

The check runs again just before the tasks are written, because a task may start while the spec lands. Nothing is
written then: the conversation says the spec landed and which edits to remove, and committing again writes the rest.

A new task may still name a started one as its parent or its blocker. A session on a started task never edits its text:
it [answers, makes it wait or replaces it](#a-plan).

The agent holds no write token for the tracker, so nothing reaches it until a person commits.

Labels fact does not define, such as `type:security`, are dropped and said in the conversation
([Labels](task-tracker.md#labels)).

The key of a task never changes, so there is no relinking. Runs, messages and notifications address a task by its key
and its row, and renaming it would mean rewriting history.

### A plan with a `.fact/` change

A chat may hold a plan and a [change of `.fact/`](ui-chats.md#ai-edit). One click commits both, as steps of their own:
the spec lands, the tasks are written, then the `.fact/` change opens as a PR for a person to review. The `.fact/` files
are never part of the commit that lands the spec.

The chat then stays In review until that PR is merged or closed. A PR that could not be opened leaves the spec and the
tasks as they landed, and committing again only opens the PR.

Why one click: the person agreed to all of it in one conversation. Why the PR comes last: it is the only part that waits
on a person.

### Closing tasks

A plan may close existing tasks of the tracker, any number, each in one of the two ways a person can:

- **Drop**: it will not be done. It is closed as not planned.
- **Done**: the work is there already. It is closed as completed, which lets what depends on it start.

Each carries a reason of a line or two. fact comments it on the task, naming the person who committed and the session,
then closes the task. Its open chat, if any, is settled as [Drop](ui-tasks.md) does.

The commit refuses, before anything lands and naming each one:

- a task with a run going, or whose PRs are open: stop the run, or close or merge the PR, first. One whose runs all
  ended may be closed, started or not;
- a task the plan also edits, or drops while a task it creates or edits has it as parent or blocker;
- the session's own task, whose [fate](#a-plan) the plan says apart, and a task that is not in the tracker.

A task closed by someone else in the meantime counts as closed. Closing comes after the new tasks and the edits are
written, so a commit that fails halfway has closed nothing whose replacement is missing.

The planner proposes a close only for what the person agreed to in the conversation, and names the tasks left waiting on
a dropped one, which fact [holds](scheduling.md).

Why in the plan: planning often finds that a task is already done, repeats another or is not worth doing. Closing it
elsewhere, one page at a time, left the tracker saying otherwise.

### Landing the spec

The spec lands through a PR like any change:

1. fact fetches, merges the default branch into the work branch and pushes it.
2. It opens a PR from the work branch.
3. It checks the files the PR changes against the project's planning paths, `planning.direct_paths`. It reads them from
   GitHub's list of the PR's files, never from the workspace.
4. It waits until GitHub says the PR can be merged under the repository's own rules: required checks, reviews, an
   up-to-date branch. GitHub's webhook wakes it, with polling as the fallback. A repository that requires nothing waits
   for nothing.
5. It squash-merges the PR as one commit, under the proposal's commit subject and body, followed by the PR's link and
   the tasks it creates, and deletes the work branch.

Why GitHub's rule and not one of fact's: the repository already says what a merge needs, and GitHub counts a required
check that has not started as missing, so there is nothing to guess. [A change set's CI](change-sets.md#ci) waits for
every check, since it is code and many repositories require none; here the files are already known to be planning files
alone, and every push was scanned for secrets.

A change outside the planning paths fails the commit, names the files and merges nothing.

A merge conflict pushes nothing. The agent's next turn resolves it, and the view says so.

Why a PR: the default branch can then carry a ruleset that no installation token bypasses ([Security](security.md)).

## How a chat on a task ends

A chat on a task, or on a gate of its run, starts as a discussion and has no modes to switch between. It ends as [any
chat can](ui-chats.md#chats), most often with an answer for the task, a plan, or both at once. The agent proposes the
ending, and the person confirms it with one click in the chat. The agent never ends it by itself.

Why one chat for both: a person often finds out while talking that the task itself is wrong. Sending them to another
page to plan would break the thought that got them there.

### An answer

The usual ending, on a task that is held or whose run waits at a gate. It is one of the answers its
[card](ui-inbox.md#needs-you-card) has:

- on a held task, **Reschedule** with the instructions the person and the agent agreed on, **Done** or **Drop**;
- on a gate, [the gate's answer](asking-a-person.md#talking-it-through).

From its first turn, the agent has why the task is held or what the gate asks. On a task a run already worked on, it
also reads that run's branch and handoff note, and never writes to that branch. A spec change that belongs to the task
goes into the instructions, and the next run makes it with its code.

An answer given on the card while the chat is open wins, and the chat is settled. The next run reads the conversation,
as it does every conversation of its task. When the chat holds an uncommitted plan, the card asks to confirm first,
since the plan is discarded.

### A plan

When the person asks for new tasks or for a change of the spec, the agent drafts them in the same conversation, and they
land with [Commit plan](#commit-plan). Before that the chat shows no plan and no Commit plan.

The plan also says what becomes of the task, as agreed in the conversation. Committing a plan does not close the task by
itself:

| The task | What the commit does with it |
| --- | --- |
| Stays as it is | Nothing: a hold or a gate stays open, and still waits for its answer |
| Goes on | Gives the answer agreed on with the same click, such as Reschedule with instructions |
| Waits for new tasks | Makes it depend on them. Its hold is released, and a run waiting at a gate ends, so it starts again with the agreed instructions once they are done |
| Is updated | Writes its new text and its mark, planned or ready; only for a task not [started](#commit-plan) |
| Is replaced | Closes it as not planned with a comment linking the new tasks, stops a run waiting at a gate and closes its open PRs unmerged. Its branch stays, so a new task can take code from it |

The person sees this in the panel before they commit. An agent that cannot tell which one the person wants asks.

On a planned or ready task no run has started, a plan often only updates the task. The button then reads **Update
task**. On an idea, planning is the point of the chat and the idea never stays one: the commit updates or replaces it.

### The scheduler leaves the task alone

Once a ready task's chat has started, the scheduler does not start the task until the chat is settled or discarded, also
while the chat is paused. The task's detail line says that a chat is open on it and links it. A person can still use Run
now.

Why: it could otherwise start between two messages, on the text the person is changing. A draft never expires, so after
24 hours without a message the chat also [goes to the Inbox](ui-inbox.md#needs-you-card). fact never drops the chat and
starts the task by itself, because that text may be the one the person was changing.

The same holds for a chat opened while a run goes: when that run fails, the next one waits until the chat is settled.
Why: the person is likely talking about that very failure.

## Drafts

A planning session lives as long as its *draft*, not its run. The draft is what a session whose run ended uncommitted
keeps:

- its proposal: the last run's `proposal` output;
- its conversation: the task's;
- its spec changes: the work branch;
- the agent's session file, saved to the artifact store.

Why: an open run per forgotten session filled the UI with planning tasks and open workflows for days, while everything
the session needs already outlives its run.

A draft never expires.

### Pause

A run ends `stopped` after `interactive.idle_stop` without a message (reason `idle`), or at once on **Pause** (reason
`paused`).

Leaving a session is not a failure, and a planning run's `stopped` is not a hold. It reports nothing to its task: no
`fact:needs-human` and no comment. The task shows the state it had before the session, and a session task stays open
while it holds a draft.

A draft waits in [Chats](ui-chats.md), not in the Inbox, and no planning stop sends a notification. The one exception is
a chat that [keeps a ready task from starting](#the-scheduler-leaves-the-task-alone).

### Resume

A message sent to a draft resumes it: there is no separate resume step in the chat, and the task page's Plan opens the
chat.

It starts a new run from the draft, with the message as its first turn's prompt. The run gets the stored proposal, the
conversation, the work branch and the previous run's saved agent session, so the agent resumes its own session rather
than a summary.

### Discard

**Discard** (**Discard draft** once the run ended) asks to confirm. It ends the run if one is open, deletes the work
branch in each repository, marks the proposal `discarded` and closes a session task as dropped.

The conversation and the runs stay, as history. The task's Plan then starts afresh.

A dropped session task is hidden from the Tasks tab's default list and shown by its Closed filter.

Discard is offered only while the task's last planning run is uncommitted, whatever work run followed it. It is refused
while the work branch has an open PR.

### End chat

A chat that did its work and has nothing to write, such as a question and its answer, ends with **End chat**. The agent
offers it once it thinks the conversation is over, and the person's click ends it: the agent never ends a chat by
itself. The person can also end it from `⋯`, without the agent's offer.

It writes nothing, so it is there only while the chat holds no plan, no spec or `.fact/` change and no answer to send,
and not while the agent works, as its turn may still write something. It takes one click, with no dialog, as nothing is
lost: the conversation goes to [History](chat-history.md), and a message on it starts [a new session](#after-a-commit)
that reads it. It ends the run if one is open, and works on a draft too, without starting a run.

A session task is closed as completed. A tracker task stays as it is: a hold or a gate still waits for its answer, and a
ready task may start.

Why beside Discard: Discard throws the chat away, and it is then in no list. A chat that answered a question was worth
having, and is found again in History.

### After a commit

A message sent on a committed or an ended session starts a new session with the old conversation and the keys it created
as context. It may propose edits to those of the tasks that have not [started](#commit-plan), and never reopens the old
session. **New chat** beside the composer opens an empty one.

On a task, the new session is the task's next planning run, also while a run works on the task and once the task is
closed. On a closed task it has no answer to give, and its plan leaves the task as it is.

A chat whose `.fact/` PR is open goes on in the same way, [on that PR's branch](ui-chats.md#once-the-pr-is-open).

A task's page links the session that planned it.

Past sessions are in Chats' [History](chat-history.md). They are plain tasks: a session task shows as Done ("Planned 3
tasks"), and a session on an existing task is one of that task's planning runs.
