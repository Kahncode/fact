# Task tracker

The issue tracker is where work starts and where its status is reported. This page covers what fact reads from a
tracker, what it writes back, and the labels it uses. fact's own copy of the tasks is in [Task mirror](task-mirror.md),
and what makes a task start is in [Scheduling](scheduling.md).

## Task sources

Task ingestion is modular. GitHub Issues is the first tracker and Linear the second; others plug in behind the same
interface.

A *task source* reads one task and its relations, comments on it, sets its labels, advances its status, links its PRs
and closes it. It also answers whether an ancestor is not ready and whether a dependency is done.

A project names its tracker as `task_source` in `.fact/project.yaml`. One that names none has only internal tasks.

A task key carries its source: `gh:acme/app#123`, `lin:APP-123` or `fact:<project>/<name>`. Branch names use a safe
form, such as `fact/gh-123`.

Ready work is never listed through the source. The scheduler picks from the task mirror.

*Internal tasks* are tasks whose source is fact itself: [scheduled tasks](scheduled-tasks.md), session tasks, and the
tasks fact creates, such as an AI edit's. They never appear in the tracker. Their labels and state live in the factory
database, which is their truth.

A project has one tracker beside its internal tasks, told apart by the key's prefix. Several trackers per project wait
for the multi-repository design.

## Where issues live

- A project of one repository: that repository's own GitHub issues.
- A project of several: a repository the person names, by default the project's home. Any repository of a project may
  hold tasks and reference the others' issues.
- Or a Linear team or project.

## GitHub Issues

An open issue labeled `fact:ready` in a task repository of the project is a candidate. Removing `fact:ready` from an
issue whose run is going does not stop the run; stopping it in the UI does.

fact reads from an issue:

- its work type, from the `type:*` label other than `type:epic` and `type:human`, whatever the label order;
- its complexity, from `complexity:*`;
- its priority, from `priority:*`, the highest when there are several;
- its acceptance criteria, from the checklist under an "Acceptance criteria" heading;
- its assignees, who are [asked to review](reviews.md#who-is-asked-for-a-review) its PRs. Assigning an issue never
  starts or holds it.

`type:incident` runs as a bug until incidents have a design of their own.

### Dependencies

On GitHub, dependencies are the blocked-by links, the open sub-issues, and `Depends on #3, owner/other#4` lines in the
body.

A dependency is done when its issue is closed as completed, or was closed before GitHub recorded a reason, or when it is
a merged PR. One closed as not planned or as a duplicate is not done, and neither is an issue the App cannot read.

On Linear, dependencies are its blocking relations.

### What fact writes

| Event | What the issue gets |
| --- | --- |
| A run starts | A comment with the run's link, and the status In progress |
| A gate opens | `fact:needs-human`, and a comment asking its question and saying how to answer |
| The gate is answered, on the issue or in the Inbox | The label removed |
| PRs open | One comment listing them, and the status In review |
| A run end [holds the task](scheduling.md#the-label-is-the-hold) | `fact:needs-human`, and a comment saying why it is held and how to release it |
| A blocker closes without completing | The label and a comment, on the issue it blocks |
| The whole change set merges | Closed as completed |

Adding `fact:needs-human` never removes `fact:ready`. How a question is answered on the issue is in [Asking a
person](asking-a-person.md).

A failed write-back is logged and never fails the run.

The run-start and PRs-opened comments stay although the UI shows the same. They are the trace on GitHub for people who
never open fact.

No label says that a task is running. The runs table already knows it, and a label costs two API calls per run and goes
stale on every end nobody reports.

### Closing

A change set of one PR closes its issue through GitHub: the PR's body carries `Closes owner/repo#n`, always fully
qualified since the task repository can differ from the code repository. GitHub then closes the issue when the PR
merges, even after the run that opened it stopped or failed.

The PRs of a larger change set carry `Part of owner/repo#n`, which links without closing.

fact also closes the issue itself, as completed:

- once the whole change set is merged, which covers the larger ones; closing an issue GitHub already closed does no
  harm;
- when a run ends `nothing_to_do`, after a comment naming the run and its reason;
- when a run ends `succeeded` with only a `tasks` output, after a comment naming the keys it filed;
- when a parent without a work type has no open sub-issue left;
- when a person chooses Done on a [human task](planning.md#human-tasks).

## Issue status

A task's status says where it stands in the tracker's workflow. On GitHub it is the native issue status (Backlog, Todo,
In progress, In review, Done, Not planned, Duplicate), on Linear the workflow state.

fact only pushes the status forward and never reads it to decide anything. Labels are the trigger (`fact:ready`), the
plan gate (`fact:planned`) and the hold (`fact:needs-human`).

Why the status is not the trigger: GitHub moves it by itself (assigning a person, linking a draft PR, syncing a GitHub
Project), so approval would leak to every automation that writes it. Its fixed set also has nothing for an issue held
for a person. fact leaves GitHub's own moves alone.

The status is still worth writing: people see where work stands in GitHub's own views and filters, as they would in
Linear, at no risk to scheduling.

| Who | Moves |
| --- | --- |
| Whoever plans | Backlog on an issue created or left `fact:planned`, Todo on one created or set `fact:ready`, and on a human task |
| A run's start | Backlog, Todo or no status to In progress |
| A run's PRs opening | In progress to In review |
| Closing | Done, Not planned or Duplicate, set by the tracker |

The scheduler sets no status.

Each move reads the status first and moves only forward: never back, and never over a status a person set further on.
Writing In review again after GitHub did is harmless, and it covers `Part of` PRs and PRs in other repositories.

A run end leaves the status where it is. A held, stopped or failed task has started, so it stays In progress or In
review, and `fact:needs-human` says it waits for a person.

## Linear

fact picks up only issues labeled `fact:ready`, in a Linear team or project mapped to a project of the factory. Issues
without the label can be written, planned and refined freely.

Webhooks bring the changes to a hosted factory. One without webhooks polls the Linear API every 30 seconds.

Linear's native priority is read instead of a label: Urgent, High, Medium, Low, or No priority, which counts as medium.

- Planning sets Backlog or Todo, as on GitHub.
- On start: a comment with the run's link, and In Progress, forward only.
- On PRs opened: a comment with the links, and In Review.
- On merge of the whole change set: Done.
- On a hold or a waiting gate: a comment saying what is needed.

## Labels

The names are the same in every task source: label groups in Linear, plain labels on GitHub.

| Label | Set by | Meaning |
| --- | --- | --- |
| `fact:ready` | You, or the planner | The factory may pick this issue up. A sub-issue also needs every ancestor ready, and waits on every ancestor's dependencies |
| `fact:planned` | The planner | Planned, not approved. A parent stays so until you approve its plan by setting it `fact:ready` |
| `fact:idea` | You, the planner, or a run's follow-ups | Not planned yet ([ideas](planning.md#ideas)). fact never runs it until it is planned or marked ready |
| `fact:needs-human` | The factory, or the planner on a human task; removed by your answer on its card, or by hand | Waiting on a person. The factory does not touch the issue until a person answers |
| `fact:factory-<name>` | A maintainer | Routes the issue to the factory of that name instead of production |
| `fact:auto-merge`, `fact:needs-review` | The factory, on PRs | How [classify](change-sets.md) routed the change set. A PR carries exactly one |
| `type:incident`, `type:bug`, `type:feature`, `type:chore` | You or the planner | The work type, one per issue |
| `type:epic` | You or the planner | For people: a parent holding a plan. It can sit beside a work type, and fact ignores it |
| `type:human` | You, the planner, or a run's human actions | A [human task](planning.md#human-tasks): only a person can do it. Always with `fact:needs-human`, never beside a work type. fact never runs it nor lets it be marked ready, whatever else it carries |
| `complexity:trivial`, `complexity:standard`, `complexity:complex` | You or the planner | How large or risky the change is. The default is standard |
| `priority:urgent`, `priority:high`, `priority:medium`, `priority:low` | You or the planner | Orders ready tasks within a project. The default is medium |

`fact:idea`, `fact:planned` and `fact:ready` are the steps of one state: an issue carries one of them. Whatever sets one
in fact removes the other two. Where labels edited in the tracker leave several, `fact:ready` wins, then `fact:idea`.
Why ready wins: a person who adds it means the task to start. A human task is never ready, whatever it carries.

Only the factory named by `fact:factory-<name>` (such as `fact:factory-staging`) may start the issue, and every other
factory treats it as not ready. Without one the issue is production's. Two on one issue hold it with `fact:needs-human`.

### Labels a proposal may set

When fact writes a planning proposal, the labels a task gets are fact's to decide, not the agent's. A task may get:

- a `type:*` and a `complexity:*` of the table above, but for `type:human`;
- any label outside the `fact:*`, `type:*`, `complexity:*` and `priority:*` namespaces.

Anything else, such as `type:security`, `complexity:small` or a `fact:*` or `priority:*` label the proposal's own fields
decide, is dropped and never created on the repository. An edit never removes a `fact:*` or `priority:*` label either.

A dropped label is always named: in the result and its log, in the planning conversation, or as the `follow_ups` step's
warning.

A task the proposal marks human gets `type:human` and `fact:needs-human` from that field, and no `complexity:*`.

A run's follow-up issue carries `fact:idea` alone. Each of its human actions carries `type:human` and
`fact:needs-human`.

### Sync labels

**Sync labels** in a project's Settings creates these labels on its task repository, and fixes the colour, description
and case of the existing ones. It never deletes a label.

## Still open

- **GitHub's native issue metadata.** GitHub has a Priority issue field and native issue types, both aimed at
  organizations, and fact reads neither. An option is to map them (the field's values one to one; Bug to `bug`, Feature
  to `feature`, Task to `chore`), with the field or type winning over the label. To revisit when fact serves an
  organization's repository.
