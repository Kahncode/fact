# Planning sessions

A planning session is the conversation in which a person and the planning agent turn an idea or a task into a plan. This page covers starting one, what it costs in compute, what it keeps between runs, and the one commit that writes it. What a plan must contain is in [Planning](planning.md), and the screen is in [Chats](ui-chats.md).

## The planner

A planning session is a planning run built on the *interactive session*: a durable, resumable conversation between a person and an agent working in a run's workspace. AI edit uses the same one, and so does any gate talked through.

Why one primitive: every feature that waits on the planner needs the same thing, so it is built once.

An interactive session runs on its run's runner pool: a project's sessions on the project's pool. A new project's setup runs on the factory's, since the project has no runner yet.

The person talks to the planner in the web UI, never through a comment on the issue: that entry point is a risk. A mention of the App during a planning run gets a reply pointing to the planning view.

### Starting

**New task** opens an empty planning page. No task or run exists until the person's first message, so leaving the page before it leaves nothing in the history.

**The workspace is prepared while the person types.** The first keystroke in a new chat, or in a draft's, asks the project's runner to prepare the session: the shared container, the folder with its clone, and the agent process. The first message then takes the prepared session.

- It is best effort. With no free runner, or on a pool that cannot prepare ahead (`github`), the first message prepares the session itself.
- It takes no slot and no model call, and records nothing.
- One not taken within 5 minutes is removed. A person has one at a time per project.

Why: preparing took 14 s and starting the agent 8 s more in the first hosted sessions, all of it after Send, when the person is watching.

The first message creates the session's internal task, `fact:<project>/plan-<n>`, never in the tracker and with the message as its body, and starts its planning run.

**Plan** on a task's page (an issue, an idea, a planned task) starts a planning run on that task. That run is the task's planning session, and the task shows `planning` while it is open.

Plan is off while the task has a run going, as any start is.

A planning run starts and resumes past its pool's cap, as onboarding does, since a person waits on it. This is fine on a machine of one's own; at a larger scale planning needs pools that start compute on demand.

### Messages

A person is never left wondering whether the session heard them.

Their message shows in the conversation the moment they send it, pending until the session takes it. A refused one is removed and its reason shown.

A running turn shows at once and counts its seconds. It names only a real wait: for a slot, for the workspace, for a draft being restored ([Chats](ui-chats.md#what-a-person-always-knows)).

The reply ends the turn. The checkpoint after it runs in the background: the person reads, types and sends meanwhile. It sends only what the turn changed, and a turn that changed nothing saves and checks nothing. Any check it runs uses the fact version installed on the runner, never one downloaded for the turn.

A message sent while a turn or its checkpoint runs is queued, not refused. It is shown as queued with Cancel, and sent as the next turn as soon as the checkpoint ends.

At most one message is queued: a second replaces it, and the person is told. It is held as workflow state, so it survives a worker restart.

Commit plan and Pause are refused while a turn or its checkpoint runs. Interrupting a running turn is not offered.

### Skills

A person can start a session, or any message in it, with one of the repository's skills: `/<name>` and its arguments ([Commands](harnesses.md#commands)).

The skill is a way of working inside the planner's rules, which win wherever the two disagree. A skill that says to push to the default branch, switch branches or write issues is followed up to that point: the spec edits stay on the work branch, the tasks go into the proposal, and the planner says so in its reply.

Why: Commit plan is the only way anything lands, and the agent holds no token to do otherwise. Without the rule the skill would only fail there.

`/compact` changes neither the proposal nor whether the plan is complete, so Commit plan stays as it was.

## Interactive sessions resume fast

A person waits on every turn, and planning only reads the code, so resuming must cost seconds.

Three targets, measured as acceptance criteria:

- the person's message and the live turn show within 100 ms of Send, whatever the runner does;
- a warm turn adds about 2 s to the model's time, before and after it together;
- a cold start or resume reaches its first token within 10 s, and within 5 s on a prepared session.

**The workspace is light.** Every repository of the project is checked out from the runner's repository cache: a fetch and a local clone sharing its objects, never a fresh clone from GitHub. No setup command runs and nothing of the repositories is executed.

Why a clone and not a worktree: on `docker`, runs sharing the cache would take over each other's worktree registrations.

On the `docker` pool the sandbox is fact's [stock image](sandboxes.md#the-stock-image), shared with onboarding, not the project's own.

The agent reads, searches, edits files and runs git, and nothing else.

## Light sessions share a sandbox per pool, and nothing waits on disk

On `docker`, the runner keeps one long-lived container of the stock image per project pool. It holds every chat of that pool (planning and AI edit), each a folder of its own with its own clone and its own agent process.

On `local`, each session is such a folder on the runner's disk, with no container.

Why: a container per chat costs seconds and memory per session, and a chat nobody returns to must cost nothing.

Sessions of one project can read and write each other's folders. This is accepted: they are the same project's, run for its members, and their agents only read, search, edit and run git. It is the one exception to [sandboxes sharing nothing writable](sandboxes.md).

Projects never share a container, and the repository cache stays read-only. A session on the factory's pool (a new project's setup, an AI edit of a config that does not read) keeps a container of its own, since that pool serves every project.

A run holds its slot and workspace only while the person works: during a turn, and for `interactive.idle_stop` (30 minutes) after its last reply. Then the run ends and the session lives on as its [draft](#drafts).

Nothing of a session stays on disk once its run ends, whatever ended it: an idle stop, Pause, a commit, a discard or a failure. The end:

1. checkpoints the work branch;
2. saves the agent's session file to the artifact store;
3. ends the session's agent process;
4. deletes its folder.

The shared container stops once no session used it for `interactive.idle_stop`. A runner that starts removes the folders of runs that already ended, and `fact cleanup` removes anything left.

A session left alone for any time is revived from what lives off the machine: its work branch, its `proposal` output, its conversation and its saved session file.

## Spec and backlog edits stay in the session until its commit

The agent edits the spec in its workspace, but nothing reaches the default branch or the tracker before **Commit plan**.

Each checkpoint pushes the session's work branch, `fact/<safe key>`, as any run's task branch. A workspace torn down loses nothing, and a resumed session continues from the branch.

The work branch is never rewritten, and fact never force-pushes.

## Proposal and commit

Every reply may carry the current *proposal*, which with the spec changes in the work branch is the whole of what the session will write. It holds:

- the tasks to create: any number, with or without a parent and dependencies, each with its body, acceptance criteria, labels and priority;
- the edits to existing tasks;
- each task's mark, planned or ready, by how complete its plan is;
- what becomes of the session's own task when it is a tracker task: *edited* into its plan and marked planned or ready, or *superseded*, closed as not planned with a comment linking the tasks created;
- the subject of the commit that lands the spec: one line, a conventional commit subject saying what was decided, never only a task key;
- the commit's body: the decisions, one line each.

A proposal with spec changes and no subject is not complete: the planner is asked for it by itself, and Commit plan stays off until it is there. There is no default subject. Why: the default named only the session's key, which told a reader of the history nothing.

The planner follows the [sizing rules](planning.md#breaking-work-down); nothing else about the shape of a breakdown is enforced.

The proposal is stored on the run as its `proposal` output after every turn and after every edit by the person. It is in the database, so a session whose run stopped reopens exactly where it stopped.

The planner says in its answer whether the plan is complete. **Commit plan** is enabled only then, and any new message from the person clears it.

### Commit plan

Commit plan is one operation, in this order:

1. It lands the spec changes, below.
2. It writes the tasks through the [task source](task-tracker.md), parents first, with their [status](task-tracker.md#issue-status). This is a control activity, idempotent by a marker.
3. It ends the session: the run ends `succeeded` with the `tasks` output. A session task is closed as completed and points at the tasks it created.

A commit that fails is retried by pressing it again. There is no Apply before it and no Finish after it.

Why one commit: writing in the middle of a session could leave half a plan in the tracker, and nothing a person has not agreed to may land.

A proposal that leaves the session's tracker task an idea is refused.

A proposal that edits a *started* task is refused too, before anything lands, naming each one. A task is started once a run that is not a planning run was started on it, whatever became of that run. The agent works from the text it was given at the start, so an edit would not reach it and would leave the issue saying something other than what is being built. New or different work is a new task; a correction goes to the run as an [instruction](asking-a-person.md#instructions), or the person stops it.

The check runs again just before the tasks are written, because a task may start while the spec lands. Nothing is written then: the conversation says the spec landed and which edits to remove, and committing again writes the rest.

A new task may still name a started one as its parent or its blocker. A session on a started task whose run ended supersedes it instead of editing it.

The agent holds no write token for the tracker, so nothing reaches it until a person commits.

Labels fact does not define, such as `type:security`, are dropped and said in the conversation ([Labels](task-tracker.md#labels)).

The key of a task never changes, so there is no relinking. Runs, messages and notifications address a task by its key and its row, and renaming it would mean rewriting history.

### Landing the spec

The spec lands through a PR like any change:

1. fact fetches, merges the default branch into the work branch and pushes it.
2. It opens a PR from the work branch.
3. It checks the files the PR changes against the project's planning paths, `planning.direct_paths`. It reads them from GitHub's list of the PR's files, never from the workspace.
4. It waits until GitHub says the PR can be merged under the repository's own rules: required checks, reviews, an up-to-date branch. GitHub's webhook wakes it, with polling as the fallback. A repository that requires nothing waits for nothing.
5. It squash-merges the PR as one commit, under the proposal's commit subject and body, followed by the PR's link and the tasks it creates, and deletes the work branch.

Why GitHub's rule and not one of fact's: the repository already says what a merge needs, and GitHub counts a required check that has not started as missing, so there is nothing to guess. [A change set's CI](change-sets.md#ci) waits for every check, since it is code and many repositories require none; here the files are already known to be planning files alone, and every push was scanned for secrets.

A change outside the planning paths fails the commit, names the files and merges nothing.

A merge conflict pushes nothing. The agent's next turn resolves it, and the view says so.

Why a PR: the default branch can then carry a ruleset that no installation token bypasses ([Security](security.md)).

## Drafts

A planning session lives as long as its *draft*, not its run. The draft is what a session whose run ended uncommitted keeps:

- its proposal: the last run's `proposal` output;
- its conversation: the task's;
- its spec changes: the work branch;
- the agent's session file, saved to the artifact store.

Why: an open run per forgotten session filled the UI with planning tasks and open workflows for days, while everything the session needs already outlives its run.

A draft never expires.

### Pause

A run ends `stopped` after `interactive.idle_stop` without a message (reason `idle`), or at once on **Pause** (reason `paused`).

Leaving a session is not a failure, and a planning run's `stopped` is not a hold. It reports nothing to its task: no `fact:needs-human` and no comment. The task shows the state it had before the session, and a session task stays open while it holds a draft.

A draft waits in [Chats](ui-chats.md), not in the Inbox. No planning stop sends a notification.

### Resume

A message sent to a draft resumes it: there is no separate resume step in the chat, and the task page's Plan opens the chat.

It starts a new run from the draft, with the message as its first turn's prompt. The run gets the stored proposal, the conversation, the work branch and the previous run's saved agent session, so the agent resumes its own session rather than a summary.

### Discard

**Discard** (**Discard draft** once the run ended) asks to confirm. It ends the run if one is open, deletes the work branch in each repository, marks the proposal `discarded` and closes a session task as dropped.

The conversation and the runs stay, as history. The task's Plan then starts afresh.

A dropped session task is hidden from the Tasks tab's default list and shown by its Closed filter.

Discard is offered only while the task's last run is an uncommitted planning run. It is refused while the work branch has an open PR, because the work branch has the task branch's name, which the task's later runs reuse.

### After a commit

A message sent on a committed session starts a new session with the old conversation and the keys it created as context. It may propose edits to those of the tasks that have not [started](#commit-plan), and never reopens the old session. **New chat** beside the composer opens an empty one.

A task's page links the session that planned it.

Past sessions are plain tasks: a session task shows as Done ("Planned 3 tasks"), and a session on an existing task is one of that task's planning runs.
