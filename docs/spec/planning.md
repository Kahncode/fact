# Planning

Planning is everything before execution: refreshing a task against the code as it is, settling the open questions with a
person, writing the plan and its acceptance criteria, and breaking it into tasks. This page says what planning produces
and by which rules. The conversation itself, its drafts and its commit are in [Planning sessions](planning-sessions.md).

One planning agent does all of it, with every repository of the project checked out. Without the code in front of it, it
cannot plan correctly.

Planning is a run of the project: the workflow named in `workflows.chat` of `.fact/project.yaml`, which runs [every
chat](project-config.md#what-projectyaml-sets). The stock workflow is `chat`, which a project gets by extending the
stock. Its cost and its prompt are the project's.

The stock prompt, `.fact/prompts/chat.md`, holds the method below. Each project tunes it.

Execution starts only from a task that holds a plan. Execution workflows have no plan gate: the labels are the approval.

## Steps

### Refresh

The planner reads the task and what changed in the repositories since it was written. It reads the project's context:
README, `docs/`, `AGENTS.md` or `CLAUDE.md`, decision records, the backlog page and `.fact/context/`.

### Grill

The planner lists the open design questions and sorts each into resolved (answered by the task, the code or the
conventions) or open, leaning towards open.

It asks the open ones in rounds, each with a recommended answer, and writes each decision into the spec as it is made.

This step is essential. Only trivial tasks skip it.

Unanswered questions wait without a timeout.

### Triage

The planner proposes the task's work type, complexity and priority, as [labels](task-tracker.md). The project's [`route`
hook](workflow-routing.md) chooses the workflow from the task, and the harness and model are the workflow's code, so the
planner chooses none of them.

It asks for the priority, suggests one, and sets the one the person confirms.

A task's [order](scheduling.md#order) follows its own priority alone, so the planner keeps linked tasks in step:

- A sub-issue gets its parent's priority, unless the person says otherwise.
- When a task is given `high` or `urgent` and waits on tasks of a lower priority, the planner offers to raise those to
  the same level.

### Plan

The task's body is rewritten with the plan: context, approach and acceptance criteria. The original text stays in a
collapsed section.

The body always holds the latest plan. Every later planning pass updates it again.

### Break down

Work bigger than one run becomes sub-issues, each one coherent change a single session can finish, linked by
dependencies. The rules are in [Breaking work down](#breaking-work-down).

### Approve

The planning run marks each task it writes `fact:ready` when its plan is complete, or leaves it `fact:planned`.

Sub-issues are created `fact:ready` under a parent created `fact:planned`, because the parent's label is the gate.
Approving the whole plan is setting the parent `fact:ready`, which releases its ready sub-issues ([Parent
issues](scheduling.md#parent-issues-and-sub-issues)).

## Acceptance criteria are the contract

Each criterion can be checked: a test to add or pass, a command and its expected result, or a behaviour a reviewer can
verify. Never repeated or loaded runs of a test: the result depends on the machine, and passes do not prove a race is
gone.

The implementing agent works to them, the agent review checks each one, and the run graph shows which passed.

## Breaking work down

Subtasks exist to keep each agent's context small, because quality degrades fast when one session carries too much.

Splitting has a cost too. Every run takes about 30 minutes plus CI, and dependent sub-issues run one after another, so
related changes one session can carry stay in one sub-issue.

Size by the agent's effort, not by concern. What shares context goes into one task, even a `complex` one of an hour or
two.

Split for:

- independent work that can run in parallel;
- different contexts;
- a part that waits on a person; a step only a person can take is a [human task](#human-tasks);
- a small foundation the rest needs first;
- a task past its context budget.

Count the longest chain in runs, and aim for at most three.

Each subtask is one change set. A dependent subtask waits until the one before it has merged.

Planning never changes code. A change, however small, becomes a task: a near-trivial one is `complexity:trivial`.

### Dependencies only where the work needs them

A subtask depends on another only when it cannot be done before that one has merged: it builds on its code, interface or
migration, or its tests could not pass without it.

Sharing files or an area, a reading order or tidiness is not a dependency.

Independent subtasks run in parallel, and each resolves its own merge conflicts, as fact [does not serialize
merges](change-sets.md). Planning keeps conflicts rare by splitting along file and package boundaries.

### Plan for the scheduler

A plan is also a schedule, and the pool never sits idle while work waits. The breakdown is as wide as it can be and as
shallow as the work allows, so most tasks are ready at once and the longest chain is short.

A task likely to wait on a person (an open design question, a review, a human action, a risky change) holds everything
that depends on it. Such a task stays off the critical path: nothing depends on it unless it truly must, and work that
does not need its outcome is split out so it can run meanwhile.

The first task of the longest chain gets a higher priority than its siblings, so the chain starts first.

## Human tasks

A *human task* is a task only a person can do: turn on a repository setting, create an account, add a secret, check
something by hand in another service.

The planner files one for each such step the plan needs. It never leaves the step as a line in the spec or under another
task's `Out of scope`. Why: nothing tracks a line of text. The work merges, nobody takes the step, and the feature fails
in use.

It carries `type:human` and `fact:needs-human`, and no `fact:ready`, work type or `complexity:*`. fact never runs it and
it can never be marked ready. The label `type:human` is what lets **Done** close it: on any other held task, Done only
releases the hold, and the scheduler would then start an agent on work the person just did.

Its body says what to do, where, and how to check it worked, for a person who did not follow the session. Each step
links the exact page to open and writes out every value to enter. Why: a person's time is the scarcest thing in the
factory, and an agent can look up a page or a name once for them.

Dependencies say when the step is due:

- a step the agent's work cannot be done without, such as a secret its tests read, blocks that task;
- a step that only makes sense after a merge, such as turning on the service a new workflow deploys to, is blocked by
  the task that adds it.

A human task [reaches the Inbox](ui-inbox.md#a-human-task) only once it is due: everything it depends on is done, and
every ancestor is ready. Why: asking earlier asks for something the person cannot do yet.

A person closes it as completed, with Done or in the tracker, which unblocks what depends on it.

A task is not complete while its body asks a person to do something: the planner splits that part out before marking the
task ready.

## Ideas

An *idea* is an issue labeled `fact:idea` that nobody has planned yet. The [task mirror](task-mirror.md) keeps it and
the Tasks tab lists it in the state `idea`.

fact never runs an idea. It stops being one in two ways:

- **Plan** opens its session, whose commit makes it a planned task or replaces it.
- A person marks it ready, or labels it `fact:planned` in the tracker, when its text already says enough. Mark ready
  replaces `fact:idea` with `fact:ready`, and the task may start like any other.

Why a person may skip planning: they read the idea and decided it is good to go, and a switch that says ready while
nothing starts would lie to them.

The project's backlog page stays the planner's context and is edited like the spec.

## Follow-ups

A run that implements, fixes or reworks never asks anyone about work outside its task. Its sessions (`implement`,
`fix_checks`, `fix_ci`, `address_review`) may answer `follow_ups`, each a title and a markdown body.

A follow-up has no status and no label field, so an agent cannot express anything but an idea. An answer with a status,
a label or an unknown field is refused as invalid, never downgraded, and listed on the step.

### The bar

Filing a follow-up is the exception. It is held to the bar of a code review finding: a real problem the agent checked,
worth a person's time, never a nitpick, a speculation or a restatement of the task. Most runs file none, and an empty
list is the expected answer.

Each body is written for a person who does not know that code. It opens in plain words:

1. the area of the product it is about, and what that part does, not only a module path;
2. what a person would notice: the symptom or limitation seen from the UI or GitHub, or that nothing shows and it is an
   internal cost;
3. why it matters, or what happens if it is left.

The technical detail comes after: files, functions, the proposed change, and what existing code it would replace or
remove.

### Checked against what is open

The run keeps the follow-ups of every passed session, deduplicated by title. Before filing, a read-only `dedupe` session
with no workspace gets them with the project's open tasks from the mirror: key, title, state and the start of the body,
for ideas, planned and ready tasks.

It answers one of these for each follow-up, and fact, never the agent, writes the result:

| Answer | What fact does |
| --- | --- |
| `new` | Files it, below |
| `adds_to` an open idea, with the text to add | Appends a section `From <run> on <task>` to that idea's body, once, by a marker |
| `covered` by an open task, with why | Drops it, and lists it on the step with the task that covers it |

The text goes into the idea's body and not into a comment, since the body is what a planning session reads. Only an
idea's body is ever edited, never the approved text of a planned or ready task.

A session that fails or answers something invalid changes nothing: every follow-up is filed as `new`, so none is lost.

### One idea per run

A framework step at the run's end, `follow_ups`, files all the `new` ones as one `fact:idea` issue, with no status and
no other label. It is not a project step, and a project writes no code for it.

A run files at most one idea, whatever the number of items, and there is no cap on the items it holds. Why: a person
then triages one notification per run, not a stream of them.

The issue is written by the same code as a planning proposal, once per run, idempotent by the proposal's marker.

Its title is `Follow-ups from <task title>`. Its body opens with a line naming the task (linked), the run and its PRs,
then holds one section per follow-up: its title as the heading and its body whole.

What the step created, and each idea it appended to, is the run's `tasks` output. A run that only left follow-ups ends
`succeeded`. Having no change set, it closes its task as completed with a comment naming the key it filed, and the task
is never held nor started again.

A failure to create the issue is a warning on the step and never changes the run's outcome.

The new issue always sends one `task_filed` [notification](notifications.md), since no person files a follow-up. Its
card has **Plan** and **Drop**. A retry sends no second one, and an idea that only had a section appended sends nothing.
A notification that fails is logged and never changes the step.

**Plan** turns the idea into planned tasks, split as the session decides.

### Human actions

The same sessions may also answer `human_actions`, each a title and a markdown body: a step only a person can take for
the task's result to work, which the plan did not foresee. A step the run cannot go past is not one: the session is
`blocked` and [asks the person](asking-a-person.md).

Most runs have none. The agent never leaves such a step as prose in the PR alone.

The `follow_ups` step files each as its own [human task](#human-tasks), never inside the idea. Why: an idea asks to be
planned, and this only needs doing. A human task never runs, so filing one gives an agent no way to start work.

- It is blocked by the run's task, so it reaches the Inbox once that task is done: its change merged, or nothing was
  left to change. After a run that failed, it waits for the run that completes the task.
- Its body opens with a line naming the task (linked), the run and its PRs, so the person sees that an agent wrote it,
  then holds the agent's body whole.
- fact sets its labels. An answer with a status, a label or an unknown field is refused and listed on the step, as for a
  follow-up.
- It is filed once per run and action, by a marker, and joins the run's `tasks` output.
- It sends no `task_filed`: its `task_held` tells the person once it is due.

They are filed whenever follow-ups are, whether or not the run has a change set. Why: a run may find that the code is
right and only a person's step is missing, and that step must not be lost when its task closes.

The `dedupe` session checks them too, against every open task, human tasks included, so a step the planner already filed
is not filed twice. It answers `new` or `covered`, never `adds_to`. When it fails, each is filed as `new`.

## Planning outside fact's UI

A person may also plan in Claude Code and file the issues by hand. The session then follows the same rules, sets the
same labels and [statuses](task-tracker.md#issue-status), and may make a near-trivial change directly instead of filing
it, which is faster than a run. The procedure is in [Writing issues](../guides/issues.md) and
[Planning](../guides/planning.md).

## Where the spec lives

The spec stays in the project's repository. It is a known liability: an execution agent reads design newer than its
task's plan. Moving it out is in the [backlog](backlog.md).
