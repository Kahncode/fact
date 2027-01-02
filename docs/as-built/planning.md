# Planning

How a planning session starts, where its work lives, what Commit plan writes, and how fact files tasks: proposals,
unattended reports and follow-ups. The conversation, idle stop and drafts are in [Interactive
sessions](interactive-sessions.md).

## Starting a planning run

| Route | What it does |
| --- | --- |
| `POST /projects/{project}/planning-sessions` | New task: creates a session task from the person's first message and starts its run. `about` names [what the chat is about](#session-tasks); `results` makes it a [chat on results](gate-and-results-chats.md#a-chat-on-results), which has endings. Both together are a 422 |
| `POST /projects/{project}/tasks/{key}/plan` | A chat's first message on a task: starts a planning run on any task, the message its first turn's prompt; on a draft, it resumes it. A [gate's chat and a chat on results](gate-and-results-chats.md) go on by it too |
| `GET /projects/{project}/chat-about` | The name of one thing a new chat may be about (`subject`, `ref`) |

Both `POST` routes run the workflow the project names in `workflows.chat` (422 when it names none), with the run trigger
`plan`, and answer the task's key and the run. fact's own is `.fact/workflows/chat.py`, and a project that extends the
stock gets it.

They are a person's start: they ignore the pool's cap, the task's dependencies and its ancestors. What the task's own
run does changes nothing.
A task whose chat has a run going is refused with a 409.

Plan and Chat in the UI call `.../plan` with the button's default message, or what the person typed in the card ([web
chats](web-chats.md#starting-a-chat)). The planner's prompt (`.fact/prompts/chat.md`) answers the first message, and
runs its planning routine (refresh, rounds of questions, proposal) only once the person asks for a plan, as "Plan this
task.", Plan's default, does.

A planning run on a task with a draft gets the draft's proposal and saved session. After a discard, Plan starts afresh.
A planning run's handoff note is never given to the next one: its memory is the saved session, the conversation and the
proposal.

An issue labelled `fact:idea` alone is not ready, so the scheduler does not start it. It becomes a task by being
planned, or by [Mark ready](task-sources.md#labels) when its text already says enough.

## Session tasks

New task has no tracker task to work on, so the session gets one of its own: the internal task
`fact:<project>/plan-<n>`. The person's first message is its body, and that message's first line its title. With
[files](interactive-sessions.md#files-a-person-attaches), it is also the run's first message, since a body holds none,
and files sent without text give the title their names. The number is one past the highest ever used, runs included, and
is never reused.

A session task never queues, and only a planning start may run it.

**What it is about.** A chat opened over a page names one thing of the project in `about`: a task, a run, a step, a
comparison, an experiment or a benchmark task (`fact.api.chat_about`). One the project does not have is a 404. The
session task keeps the reference (`tasks.chat_about`), and each of its runs gets what the thing is and its state then in
`RunInput.opening_context` (`fact.api.chat_about_context`), what others wrote as untrusted data. The person's message is
then also the run's first message, as with files. A session that continues a committed one is about the same thing. The
thing's own task is not held: the scheduler may start it while the chat goes.

| Its run | What happens to the session task |
| --- | --- |
| Commits | it closes `completed` |
| Commits with a [`.fact/` change](#a-fact-change) | it stays open while the PR is, then closes `completed` when the PR merged or the commit also wrote a plan, `dropped` when a PR alone was closed unmerged |
| Ends any other way | it stays open and holds the draft |
| Has its draft discarded | it closes `dropped` |
| Is ended by [End chat](interactive-sessions.md#end-chat) | it closes `completed` |

Plan on a closed session task is Continue. A dropped one reopens and starts afresh. A committed one, whatever became of
its PR, or one ended by End chat stays as it was: a new session task starts, whose first context is the old conversation
and the keys of the tasks it created.

A message to the ended chat of a tracker task (committed, answered or ended by End chat) starts the task's next
planning run, which reads the conversation and, after a commit, the keys of the tasks it created
(`fact.api.task_chat_context`). A task's chat and its work go side by side, so every planning run started while a run
of the task goes is told of that run too: its state, its stage, what it waits for, and that a correction goes to it as
an instruction the person sends on its page.

A closed task takes no new chat (409), but the one it has goes on: after a commit, an answer or End chat, with its PR
open, or from a draft the closing settled. A discarded one does not (`fact.api.run_start_find`). Its agent is told the
task is closed, and `RunInput.task_closed` has `subject_refusal` refuse a plan that edits the task, says it becomes
anything but `stays`, or answers it. The chat is then settled by itself alone ([Chat history](chat-history.md)).

A message to a chat whose `.fact/` PR is open, on any task, starts a new session on that PR's branch. Its first context
is the conversation and the PR's review comments (`fact.api.chat_reviews`, [Going on with an open
PR](fact-chats.md#going-on-with-an-open-pr)).

A start that fails leaves nothing new. A new session task no run references is deleted; one that a failed start's run
references is closed instead, since the run is kept; a reopened one closes again with its earlier reason. A chat on
results whose draft or PR a message was to go on with stays open as it was. A task another start already runs is left
open, as that run's: two starts of one session task at once give one run and one refusal.

A project's list of closed tasks leaves session tasks out unless it asks for `state=closed` ([Task
mirror](task-mirror.md)).

## The work branch

A planning run's workspace is light: its repositories are checked out, nothing is set up and nothing of them runs
([Sandboxes](sandboxes.md)).

A planning run works on a branch of its own, `fact/plan/<...>` (`fact.core.tasks.planning_branch`: `gh:owner/repo#12`
plans on `fact/plan/gh-12`, beside the task's `fact/gh-12`). Each clone starts it from the default branch, or from the
branch once a checkpoint pushed it, so a draft resumes on it. Every planning run of the task shares it; Commit plan
merges and deletes it, unless it stays as the PR of a [`.fact/` change](#a-fact-change), and Discard deletes it. That
PR's end deletes it too. No planning run writes the task's branch. The API chooses it when it starts the project's chat
workflow (`FoundTask.planning`, `fact.api.run_start.run_input`); a gate's chat and a chat on results have theirs the
same way, `fact/plan/gate-<...>` and `fact/plan/results-<...>`.

Why its own: once a run worked on the task, its branch holds that run's code, and a plan committed from there carried
the code with it, so the commit was refused for files outside the planning paths.

Each turn ends with a checkpoint that commits what the clones hold (`docs: planning checkpoint`) and pushes the
session's work branch, fast-forward only, once it holds a commit the default branch does not: a session that changed no
file pushes nothing. Nothing reaches the default branch or the tracker before the commit. The work branch is never
rewritten.

### The task's code

On a task with a started run that is not a planning run, the start reads the latest such run
(`fact.api.task_branches.task_work`): its branch, `fact/<safe key>` (a scheduled task's run's own), becomes
`RunInput.task_branch`, and that run's id, if it ended and left a handoff note, `RunInput.handoff_run_id`, whose note
the task block shows. Every clone copies the remote's branches, so the branch is there as `origin/<branch>` without
being checked out. The interactive step adds a section to the planner's context naming it
(`fact.sdk.interactive_prompts.with_task_branch`): the planner reads it and never checks it out, merges, commits or
pushes it, and a change the task's code needs goes into the instructions for its next run. A gate's chat reads the gated
run's branch the same way, and such a change goes into the gate's answer.

The checkpoint records in `outputs.changes` each file the work branch changes against the default branch, from their
merge base, with its diff (50 kB a file, 200 kB in all). It is read in the clone as the push happens; reading it back
from GitHub would cost the App's token on every view.

A clone whose commit stopped on a merge conflict pushes nothing at a checkpoint. The person is told, and the agent with
the next message. Once the agent commits the merge, the branch has only grown, so the next checkpoint pushes it.

The current proposal is the run's `proposal` output, stored after every turn and every edit.

## Commit plan

The person may commit once the planner's last answer said `plan_complete`, which any new message clears, once no
[question](interactive-sessions.md#questions) of the planner's is open, and once the proposal says what becomes of the
session's own task. A proposal whose session changed the spec also needs its `commit_title`: there is no default
subject. Each planning checkpoint counts the files the work branch changes (`CheckpointResult.work_files`); a turn that
called the plan complete with some and no subject is followed at once by a turn that asks the planner for it, with no
message of the person's (`fact.sdk.interactive_turns.missing_commit_title`), and Commit plan stays off until a proposal
has one. The commit is one operation, in this order. fact never pushes a default branch: the spec lands through a PR
like any change, so the branch can carry a ruleset that no installation token bypasses.

1. **`read_started_tasks`**, a control activity: reads which tasks the proposal edits, closes, replaces or makes wait a
   run has started, and whether each it closes is in the tracker (below). A refusal lands nothing.
2. **`land_plan`**, in the workspace: each clone commits what it holds, fetches the default branch and merges it into
   the work branch. Then each work branch that adds something is pushed, or the spec's own branch in a home whose
   [`.fact/` changed](#a-fact-change).
3. **`open_plan_pr`**, per repository: opens the work branch's PR, or reuses its open one, and checks its files. Its
   title is the proposal's `commit_title`; its body the decisions, the planning run's link and the tasks the commit
   writes (`fact.core.plan_message`).
4. **`merge_plan_pr`**, in stage `merge_plan`, polled until it ends: squash-merges the PR as soon as GitHub's own rules
   allow it (below), at the head that was checked, and deletes the work branch. The commit's subject is the proposal's
   `commit_title`; its body the decisions, one line each, then the PR's link and the tasks it creates, edits or closes.
5. **`apply_proposal`**: writes the tasks, [closes](#closing-tasks) those the proposal closes, then does what the
   proposal's `subject` says of the session's own task ([below](#what-becomes-of-the-sessions-task)).
6. With a [`.fact/` change](#a-fact-change), **`open_change_set`**: opens it as a PR, for a person to merge.

The run then ends `succeeded`, with the tasks as its `tasks` output.

### When it merges

A plan's PR changes planning files alone, so it waits for what the repository requires and nothing more: GitHub's
`mergeable_state` says it (`fact.worker.plan_merge`), counting a required check that has not started as missing.

| `mergeable_state` | What the poll does |
| --- | --- |
| `clean`, `unstable`, `has_hooks` | merges now: where nothing is required, no check is waited on, running or failing |
| `blocked` | waits, saying for what (the required checks pending, else a review or another rule); a required check that failed stops the commit |
| `behind`, `dirty` | lands again: `land_plan` merges the default branch in and pushes, the PR is checked again, at most 3 times |
| not computed yet | waits |

A merge GitHub refuses is read again: still held, it waits; behind, it lands again; else it stops the commit, saying
why. Polls are 30 s apart, on a workflow timer that a webhook about the PR cuts short (a check suite done, a review, a
push): the API finds the run by the `action` output's `prs` ([GitHub](github.md)). After 60 minutes of waiting the
commit stops. The whole wait is one `merge_plan` step, from its start.

Why not the change set's CI rule: the files are known to be planning files alone and every push was scanned for secrets,
so the repository's own rule is enough, and waiting for checks no rule requires cost each commit up to a minute.

### A `.fact/` change

A chat may change its home's `.fact/` beside the spec (`Interactive(chat_paths=True)`, `fact.sdk.interactive_fact`). A
turn may touch the planning paths of any repository and `.fact/**` of the home; one that touched anything else is undone
whole. Each checkpoint returns `fact_tree`, the git tree of `.fact/` when the work branch changes it. The step's
`fact-check` runs when that tree is not the one it last ran on, so a turn that left `.fact/` alone runs none, and its
result is in the session's status.

**How the `.fact/` files stay out of the spec's commit.** Both live on the one work branch, so a draft keeps both.
`land_plan` merges the default branch into it, then builds the spec's commit from its files with `.fact/` as the default
branch has it (`fact.worker.fact_change.build_spec`, in a scratch index), on a branch of its own, `fact/plan-spec/<...>`
(`fact.core.tasks.spec_branch`). The plan's PR is opened from that branch, merged and deleted with it. `open_plan_pr`
also refuses any `.fact/` file GitHub lists, whatever `planning.direct_paths` says (`planning_path_allowed`). Once it
merged, `land_plan` runs again: the work branch takes the spec from the default branch, and what is left of it is
`.fact/` alone, which its own PR then shows. Nothing is rewritten or forced: when the spec's branch is still there from
a commit that failed, the new commit is built on top of it.

Before anything lands, the commit saves what the clones hold and refuses a `.fact/` that is not the one its check passed
on. The proposal's `fact_pr` words the PR; a complete plan without it is asked for by itself, as a missing
`commit_title` is.

- **A `.fact/` change alone** opens the PR and does nothing else. It needs no `subject`.
- **A PR that could not be opened** leaves the spec and the tasks as they landed. The session's proposal becomes what is
  left, its `fact_pr` alone, stored on the run: committing again only opens the PR, and so does a draft resumed by a
  later run, whose markers would not find the tasks of the first.
- The run's change set is `open` until a person merges or closes the PR, and the chat is In review. The PR says `Part of
  owner/repo#12`, never `Closes`: the plan's `subject` decides what becomes of the task.
- **The end of the PR**, merged or closed, deletes the work branch (`fact.api.chat_branches`, as its change set is
  recorded ended), so the next chat on the task starts from the default branch and not from a change refused or landed
  already. It stays while a newer session goes on or left a draft there. A GitHub error leaves the change set open for
  the next pass.
- **A change the default branch already has** when the plan lands opens no PR: the landing says whether the work branch
  still changes `.fact/`.

The stock `chat` has `fact_docs`: fact's docs for agents are files in the workspace's `fact-docs/`, outside every clone,
which its agent reads before it changes `.fact/`.

Why a branch for the spec and not for `.fact/`: the work branch is the chat's draft, and the PR a person reviews is
continued on it.

### Its steps

Commit plan and Open PR are actions whose steps the session's status carries (`SessionStatus.action`,
`fact.core.action_steps`): each with its state (pending, running, passed, failed, skipped), when it started and ended,
its result and link, or its error. Commit plan's are `land` (the started-task check and the push), `open_pr`, `merge`
(its result says what it waits on while it runs) and `tasks`, then `fact_pr` with a `.fact/` change; Open PR's are
`save` and `open_pr`. They are workflow state, so a worker restart replays them, and each change is recorded as the
run's `action` output, which a reload and a run that ended read. The last action stays in the status until the next one
starts.

### What can stop it

A conflict in any clone pushes nothing of any repository. The merge stays in progress and the agent gets a turn to
resolve it.

Files are checked against `planning.direct_paths` from the list GitHub gives, never from the workspace's git: in the
sandbox the agent controls git, so any check run there can be made to pass. A rename counts as both its paths.

Every PR is opened and checked before any is merged, so one refused file merges nothing anywhere. The PRs then merge one
after the other, each once GitHub allows it.

fact waits until GitHub shows the PR at the head it pushed, reads the file list, then reads the head again, so the list
is of that commit. A head fact did not push, a PR with more files than GitHub lists (3,000), or one that changes nothing
stops the commit.

A required check that failed, a merge GitHub refuses or a wait past 60 minutes stops the commit with the reason, and the
PR stays open. A push refused as not a fast-forward, for a held secret or for a file over GitHub's size limit, stops it
too.

### Started tasks

A task is started once a run that is not a planning run was started on it, whatever became of that run. fact reads it
from its own runs, `GET /api/v1/projects/{project}/started-tasks` (`fact.api.routers.started_tasks`): the runs of each
key whose trigger is not `plan`, of the project or run for it, each with its run page and whether it is still open. A
control activity reads it with the run token it already holds. The issue's status is never read: fact only writes it.

`fact.core.started_tasks.started_refusal` refuses a proposal that edits a started task, the session's own included,
naming each with its open run, else the run that started it. It refuses replacing the session's task or making it wait
while a run on it other than the committing run is working; a run waiting at a gate does not refuse it
(`StartedRun.waiting`, its status `waiting`), since the commit stops that run. It refuses dropping the session's task
(`goes_on` with Drop) while a run on it is open or left its change set open (`StartedRun.in_review`), as the card's Drop
does. A task the proposal closes is refused as Drop refuses it, for an open run (one at a gate included) or an open
change set. A new task may name a started one as its parent or blocker: only edits, closes and the session's task when
it is replaced, waits or is dropped are checked.

The check runs twice. Commit plan runs it before `land_plan`, so nothing lands. `apply_proposal` runs it again before
its first write, since a task may start while the spec lands: that attempt writes nothing and fails with an
`ApplicationError` of type `TaskStarted`, whose detail is the attempt refused. The conversation says "the spec landed,
but no task was written", or "not every task was written" when an earlier attempt or commit may have written some. Once
the edit is removed, committing again lands nothing new and writes the rest, finding any task already created by its
marker. The moment between that second read and the write itself is not covered.

Once a run began writing tasks, both checks ignore a run created since, but on a task to close (`writing_since`, on
`ApplyProposalInput`). Its own writes may have started that run: an edit marks the session's task ready and the
scheduler starts it. A write that failed halfway, retried by Temporal or by committing again, would otherwise refuse
what it wrote itself, with no way out, since the session's task could then be neither edited nor replaced.
`PlanningSteps` keeps the time it first called `apply_proposal` in workflow state, so it survives a worker restart, and
forgets it when that call's first attempt was refused for a started task, which wrote nothing. Refused on a retry, it
keeps it: an attempt that failed halfway may have marked the session's task ready before a run started on a task to
close. A task the proposal edits that starts after the first write began is edited all the same, as in the moment above.

### Committing again

A commit that fails is said in the conversation and in the session's `commit_error`, and the session stays open.
Committing again is safe at any point: an open PR is reused, a merged one counts as merged, and tasks already written
are found by their marker.

A work branch whose tree equals the default branch's opens no PR, and is deleted on the remote. That test only spares an
empty PR; it is never a check of what the plan changes.

Opening a PR for a person to review and nothing else is the commit of a `.fact/` change alone, and of a session that
only edits files ([Chats that change `.fact/`](fact-chats.md#a-commit-that-only-opens-a-pr)).

## Proposals

A `Proposal` holds the tasks to create, the edits to existing ones, `close`, [the tasks to close](#closing-tasks),
`subject`: what becomes of the tracker task the session is on, and `answer`: the answer for that task agreed in the
conversation. A planning session's also holds `commit_title`, the subject of the commit that lands the spec, and
`decisions`, its body, one line each. `subject` and `answer` are `fact.core.plan_subjects`'. A gate's chat's holds
`gate_answer`, the answer to its gate. `fact_pr` is the title and description of the PR of a [`.fact/`
change](#a-fact-change), and `ending` what a chat on results proposes. A part the chat does not propose is absent, never
empty text.

`fact.core.subject_refusal` checks the subject against the task before anything lands, and `apply_proposal` again. A
session task needs no `subject`. A tracker task needs one, and:

- only `updated` edits it, and its edit marks it planned or ready;
- `waits` and `replaced` need a task created;
- `goes_on` needs the `answer`; an `answer` goes with `goes_on`, or as a Reschedule's instructions with `waits`;
- an idea (`fact:idea` without `fact:ready` in the run's input) is `updated` or `replaced`, never left one;
- a human task (`type:human`) has no next run: with `goes_on` its answer is Done or Drop, and it takes no instructions;
- a closed task only stays: nothing edits it, and it takes no `answer`.

A gate's chat's plan is about the task of the run at its gate (`ApplyProposalInput.gate`), and:

- nothing updates that task, since a run started it;
- `goes_on` needs the `gate_answer`, which goes with nothing else; `answer` only carries a Reschedule's instructions
  with `waits`;
- an internal task (a scheduled one) is not in the tracker: it only stays or goes on.

A proposal that edits a [started task](#started-tasks) is refused too, whoever writes it: `apply_proposal` checks every
proposal, an unattended one too.

### Applying one

`apply_proposal` is a control activity: the agent never holds a write token of the tracker. It writes through the
project's [task source](task-sources.md), and only GitHub Issues can create tasks today.

Tasks are created in dependency order, each after its parent and its blockers, with its links and its status: Backlog
when planned, Todo when ready or human, none for an idea. Then come the edits, the closes, and last the session's task:
a replaced one closes as not planned with one comment linking the tasks created, and one that waits is blocked by each
of them. Each task written is read back into the mirror before the activity returns.

A task with `human` set is a [human task](task-holds.md#human-tasks). It gets `type:human` and `fact:needs-human`, and
never `fact:ready`, `fact:planned` or `fact:idea`. The model refuses `human` with `ready`, `idea`, a `type:*` or a
`complexity:*` label. A `type:human` named in `labels` is dropped and said, like any label fact decides. Its marker is
found by listing `type:human` issues, beside the planned, ready and idea ones. The planning view shows its card as "for
a person", with no planned/ready toggle.

Each created body ends with a marker naming the run and the task's ref, `<!-- fact:proposed <run id>/<ref> -->`. A retry
finds the task by it and brings its title, body and labels in line, instead of creating it twice. Only markers in issues
the App created count.

The labels a proposal names are fact's to judge, since GitHub creates any label it is given. A `type:*` or
`complexity:*` fact defines is written, and so is any label outside fact's namespaces. Any other `fact:*`, `type:*`,
`complexity:*` or `priority:*` is dropped, and an edit never removes a `fact:*` or `priority:*` label by name. State and
priority come from the proposal's own fields.

Dropped labels are named by task in the result, the log and the conversation, never dropped silently.

What a commit wrote joins the run's `tasks` output (`created`, `edited`, `closed`), and the outputs of the agent step
that proposed it.

### Closing tasks

`Proposal.close` lists the existing tasks to close (`fact.core.plan_closes.TaskClose`): a `key`, an `action` (`drop` or
`done`) and a `reason`. Three places refuse one, each naming the task:

| Where | Refuses |
| --- | --- |
| The model, when the proposal is read | a key named twice or also edited; a task to drop that a task it creates or edits has as parent or blocker |
| `close_refusal`, with the `subject`'s check: Commit plan stays off, and `apply_proposal` checks again | the session's own task (a gate's chat's: the gated run's), an internal task; any close with no planning session, so a `report` or another unattended run closes nothing |
| `started_refusal`, before anything lands and before the first write | a run going, one at a gate included; a change set left open; a key that is no issue of the tracker (`CheckedTasks.untracked`: another repository's, a PR, none) |

A task whose runs all ended may be closed, and so may a held or a human one. Keys are compared whatever their case.

After the tasks created and the edits, `apply` comments once on each, naming who pressed Commit plan
(`ApplyProposalInput.author`) and linking the session's run, then closes the issue: `not_planned` for `drop`,
`completed` for `done`. The comment ends with `<!-- fact:closed <run id>/<key> -->`, so a retry posts no second one. An
issue closed already gets neither and counts as closed.

Each is read back into the mirror. Then `apply_proposal` posts the task's `plan-ending` route with `closes`, which
settles its open chat and resolves its `task_filed`, as Drop does; it answers 409 unless the committing run's stored
proposal closes that task.

`report.py` drops `close` as it drops `edit`, and `report.schema.json` does not offer it.

### What becomes of the session's task

What a `subject` asks beyond the tracker writes is the API's: once the tasks are written, `apply_proposal` posts `POST
/projects/{project}/tasks/{key}/plan-ending` (`fact.api.routers.plan_endings`) with the committing run's token, for
three of the five.

| `subject` | `apply_proposal` writes | `plan-ending` does |
| --- | --- | --- |
| `stays` | nothing | not called: a hold or a gate stays open |
| `goes_on` | nothing | gives the `answer` as the card does: Reschedule and Done release the hold with the instructions for its next run (a human task's Done closes it), Drop closes it as not planned. What the card's routes refuse is refused (409). A gate's chat's answers the gate with the `gate_answer` instead; a gate already closed is left as it is |
| `waits` | a blocked-by link to each task created | stops a run waiting at a gate, releases the hold, stores the `answer`'s instructions for its next run. A human task keeps `fact:needs-human`, which brings it to the Inbox once the new tasks are done |
| `updated` | the edit of its key | not called |
| `replaced` | its close as not planned, with the comment | stops a run waiting at a gate and closes the PRs its runs left open unmerged; its branch stays. Only the project's own runs count, and a PR recorded in a repository that is none of the project's stays open, logged and named in the answer's `not_closed_prs` |

A run stopped so is cancelled with one of `PLAN_STOPS` (`REPLACED_STOP`, `WAITS_STOP`), and its end reports nothing to
its task and notifies no one (`fact.sdk.lifecycle`): the task is closed already, or must stay released so it starts once
the new tasks are done. The instructions' author is the person who last wrote in the session. Each part is idempotent,
since the activity retries. The committing run's own chat is settled by its success, not by the route.

### Runs nobody watches

A workflow may write a proposal with no person in the loop: `self.write_tasks(proposal)`, through the same
`apply_proposal` activity. Writing sends no notification: the workflow says what it filed with `self.notify`.

`report` sends one per report: the summary, each task's key (which the web shows as its link) and title, and a chat
whose message holds the keys alone, since it is sent as the person's own words. A report with no task sends its summary,
with no chat.

## How a chat on a task ends with an answer

The planner proposes an answer in the proposal's `answer`, with no task and no spec change: the chat's panel shows it
and the person edits its instructions; the composer's Reschedule, Done or Drop sends it through the routes the task's
card uses (`POST .../release`, `POST .../drop` with `chat`, which a hold and the chat's own planning run then do not
refuse; a work run going still does). With a plan, the answer goes with Commit plan instead (`goes_on`), its edited
instructions stored in the proposal; Commit plan is off while they are too long, being stored or could not be stored
(`use-answer.ts`). An edit the person made stays when the planner proposes another answer, until they take the agent's
version; with a plan, it is stored again over the new proposal (`use-stored-answer.ts`).

Release and Drop settle the task's open chat first, from the chat or the card alike
(`fact.api.chat_answers.settle_chat`): when the task's newest planning run is not committed and not settled, whatever
work run followed it, it is ended as Discard ends a draft (`planning_drafts.end_draft`: the run cancelled and waited
for, the work branch deleted), but its `proposal` output is marked `answered`, not `discarded`. `answered`,
`discarded` and `ended` ([End chat](interactive-sessions.md#end-chat)) are the settled states (`SETTLED_PROPOSALS`):
the chat leaves Chats and no longer holds the task from the scheduler, its draft is gone, and Plan starts a new
plan, given the conversation unless Discard ended it. Its page still shows the conversation, its header reading
Answered, and the task's next run reads the conversation as every one of its task. A session task's chat is never
settled so, and a work branch with an open PR (a commit under way) refuses the answer before anything is written; a
release refused for
another reason (the task closed, instructions on a human task) leaves the chat open. On the card, Done and Reschedule
ask to confirm first while the chat holds a proposed task, edit or close, or a `commit_title` for its spec changes,
since it is discarded; a human task's Done and Drop do too.

## Follow-ups

An agent that implements, fixes or reworks may leave work for later in its answer's `follow_ups`: a title and a body,
and nothing else. A status or a label is refused, never downgraded, so an agent can express only an idea, and only a
person plans the work. Refused answers are listed on the step.

A run keeps the follow-ups of every passed session, one per title. At its end the framework files them once, in the
`follow_ups` step, whatever the end but a stop. A workflow needs no code for it.

A run files at most one idea: `Follow-ups from <task title>`, labelled `fact:idea` alone, whose body names the task, the
run and its PRs, then holds one section per follow-up. It always sends one `task_filed`, since no person files a
follow-up.

### Dedupe

Before it files, the step reads the project's open ideas, planned, ready and human tasks from the mirror (a task
labelled `type:human` is in the state `human`, whatever else it carries): the 300 most recently updated, each with the
first 600 characters of its body. The run's own task and internal tasks are left out.

With any open task, a read-only session gets the follow-ups and the list, as untrusted data, and decides for each. It
runs in the run's checkout without setup and never asks a person.

- `new`: it goes into the idea. With nothing new, no idea is filed.
- `adds_to` an open idea: its text is appended to that idea's body, once, by a marker. It sends no notification. Naming
  a task that is not an idea is refused and the follow-up filed as new, since fact never edits a task a person approved.
- `covered` by an open task: it is dropped, and listed on the step with the reason.

When the list cannot be read, the session fails, or its answer skips a follow-up or names a key not listed, every
follow-up is filed as new. The step's warning says why, so none is lost.

Filing never changes the run's outcome: a failure is the step's warning. What was created or appended to joins the
`tasks` output, so a run that only left follow-ups ends `succeeded`, or `nothing_to_do` when its agent said there was
nothing to do.

A dry run files nothing.

### Human actions

The same sessions may answer `human_actions`, each a title and a body and nothing else: a step only a person can take
for the task's result to work. The four prompts place `.fact/prompts/shared/human_actions.md`, which tells it apart from
`blocked`, and `human_task_body.md` beside it, which says how to write the body and which the planner's prompt places
too. An answer with a status, labels or an unknown field is refused and listed on the step (`rejected_actions`), as a
follow-up is. The run keeps those of every passed session, one per title, on its `follow_up_steps` component
(`fact.sdk.follow_ups`).

The dedupe session gets them after the follow-ups, in the same numbering, and answers `new` or `covered` for each. An
`adds_to` on one is refused and the action filed as new, with the warning. When the session's answer cannot be used,
each is filed as new.

The `follow_ups` step files each new one as its own human task, in the same proposal as the idea (`human: true`, ref
`human-<n>`, `n` its place on the run): `type:human` and `fact:needs-human`, blocked by the run's task, so it is due
once that task closes as completed (an internal task blocks nothing). Its body opens with the same line as the idea's,
naming the task, the run and its PRs, then holds the agent's body whole. The proposal's marker makes a retry find it
rather than create it twice. It sends no `task_filed`: its `task_held` comes once it is due. The step lists them in
`human_actions` (title to key) and those an open task covers in `covered_actions`, and they join the run's `tasks`
output.

They are filed at every end but a stop, with or without a change set or follow-ups. A failed run's human task waits for
the run that completes its task; when that run reports the step again, the dedupe session finds it covered by the open
human task.
