# Task sources

How fact reads a project's tasks and reports back to them: the task source interface, GitHub issues, labels, task states and the write-backs of a run. The copy of the tasks the scheduler reads is the [task mirror](task-mirror.md); tasks fact owns itself are [internal tasks](internal-tasks.md).

## The interface

Every caller reaches a project's tasks through the async `TaskSource` protocol (`core/src/fact/core/tasks/base.py`). The caller never knows which tracker a task lives in.

`source_for(project_config, settings, app=)` (`core/src/fact/core/tasks/sources.py`) returns a `GitHubIssuesSource` for `task_source: {type: github, repo: owner/repo}` in `.fact/project.yaml`. It returns None when the project names no `task_source`: such a project has only internal tasks.

A GitHub source uses the access passed as `app` (a run's control activities pass their run-scoped access), else the process's shared App. An App that is not configured raises `GitHubAppConfigError`.

`source_for` never returns the internal source. `key_source` (`api/src/fact/api/task_sources.py`) routes a key to its source, whichever it is, for the holds and a forced stop.

No source lists tasks for the scheduler. The scheduler picks from the mirror, then reads each candidate from its source before starting it.

In the API, a source that cannot be read raises `TaskReadError`, whatever failed: GitHub down or refusing, an unconfigured App, or unreadable project files. One error keeps callers unaware of the tracker, and one project's outage does not stop the others.

## Keys and branches

A key carries its source. `gh:owner/repo#12` is a GitHub issue; `fact:<project>/<name>` is an internal task. `parse_key` refuses anything else, and keys compare without case.

| Task | Run branch |
| --- | --- |
| A GitHub issue | `fact/gh-<number>`, shared by its runs |
| An internal task fact created | `fact/<safe key>`, shared by its runs |
| A scheduled task | `fact/<safe key>-<run number>`, fresh for each run |

A planning run on any of them works on a branch of its own, `fact/plan/` followed by the task branch's name without `fact/` (`fact/plan/gh-12`), and only reads the task's ([Planning](planning.md#the-work-branch)).

The safe key replaces every character unsafe in a workflow id, a branch or a URL with `-`.

## GitHub issues

`GitHubIssuesSource` reads one repository's issues with the App's installation token. `get` answers an issue of its own repository, open or closed, and None for a PR, an unknown issue or another source's key.

Issues, parents and blocked-by links are cached per instance, so each is asked for at most once. Use one instance per request or per start: a longer-lived one answers stale data.

### Fields

| Field | Read from | Default |
| --- | --- | --- |
| Work type | the first valid `type:*` label in the issue's order | `feature` |
| Complexity | `complexity:*` | `standard` |
| Priority | the highest `priority:*` label | `medium` |
| Acceptance criteria | the checklist under an "Acceptance criteria" heading of any level, up to the next heading | none |

`type:epic` is not a work type: the label is for people. `type:human` is not one either: it marks a [human task](task-holds.md#human-tasks), never ready. An unknown label value is ignored.

`type:incident` is read as `bug`. An incident's work is a bug fix, and a work type of its own would need every project's `route` hook to handle it.

An issue's assignees are not a field of the task. `assignees` reads them when a run [requests a review](ci-and-review.md#who-is-asked) of its PRs; an internal task has none.

### Dependencies

An issue depends on its blocked-by links, the issues its `Depends on #3, owner/other#4` lines name, its own open sub-issues, and what every ancestor depends on. Duplicates are dropped.

An inherited dependency is an ancestor's blocked-by link or `Depends on` line, never its sub-issues, which would make siblings hold each other. Inherited ones join `depends_on` like the issue's own, so every rule that follows dependencies applies without one of its own.

A dependency is done when its issue is closed as completed, when it is closed without a reason, or when it is a merged PR. Issues closed before GitHub recorded a reason have none: counting them as not done would block work forever.

A dependency closed as not planned or duplicate is not done: the work did not happen, so a person decides. A sub-issue closed for any reason is out of its parent's way, since the plan dropped it.

A dependency GitHub answers 404 for is not done, and `task_issue_unreadable` is logged: the task waits rather than start on work fact cannot verify. An ancestor's blocked-by list GitHub answers 404 for counts as empty and logs `task_blockers_unreadable`.

Parents, blockers and sub-issues in another private repository count like any other. In the API the source reads them with the [links token](github.md#tokens); a run's source reads them with its run's own, which reaches its own project's repositories alone.

A blocker GitHub still does not show is noticed from a null in the list, or from the issue's `issue_dependencies_summary`: more blockers counted (`total_blocked_by`, open and closed) than listed. A sub-issue is noticed from a null alone. `waits_on_hidden` answers whether the issue has either, or an ancestor such a blocker, and every start but one overriding dependencies is then refused (409), as for a dependency not done. What the mirror does with it, and what cannot be noticed, is in [hidden links](task-mirror.md#hidden-links).

### Parents

A parent's label gates its sub-issues through every level. A task is held while any ancestor lacks `fact:ready`; `not_ready_ancestor` names the nearest one. The walk stops after 16 levels, a guard against a cycle. A parent GitHub does not show answers 404, as no parent does, so it gates nothing.

A parent with a work type runs like any task once its sub-issues are closed. A parent without one never runs: the [task sync](task-mirror.md) closes it once it is ready with nothing left to wait on.

## Labels

| Label | Meaning |
| --- | --- |
| `fact:ready` | the task may run once nothing holds it |
| `fact:planned` | planned, not to be started yet; on a scheduled task, switched off |
| `fact:idea` | not planned: mirrored and listed, never run until it is planned or marked ready |
| `fact:needs-human` | held for a person ([holds](task-holds.md)) |

The first three are the steps of one state. `state_labels` (`core/src/fact/core/tasks/github_fields.py`) gives the label to add for a step and the two to remove: both routes below and an [applied proposal](planning.md) use it. On an issue whose labels were edited on GitHub and that carries several, `fact:ready` wins, then `fact:idea`, then `fact:planned` (`label_state`, and `open_state` below). The sync writes no label to clean it up.

No label says that a task is running. The `runs` table is the one source of that state. A label would be a second copy that goes stale whenever an end is not reported, and it would cost two GitHub calls a run.

`PATCH /projects/{project}/tasks/{key}/labels` sets ready or planned, priority, work type and complexity from the task's page. Each field given replaces every label of its prefix, `type:epic` and `type:human` aside, and the others are left alone. It refuses to set a human task ready (409). It refuses a closed issue (409) and an internal task (422).

Mark ready (`POST .../ready`) adds `fact:ready` and removes `fact:planned` and `fact:idea`, so an idea becomes a ready task. It refuses a human task (409). On a scheduled task it is the [switch](internal-tasks.md).

## Task states

`open_state` (`core/src/fact/core/tasks/views.py`) is the one rule for a task's state. The first that applies wins:

1. `closed`
2. `needs_human`: it carries `fact:needs-human`
3. `running`: it has a run queued, running or waiting
4. `idea`: it carries `fact:idea` and is not marked ready
5. `planned`: not marked ready
6. `blocked`: an ancestor is not ready, or a dependency is not done
7. `ready`

A human task that still waits on a dependency or an ancestor is `planned`, not `needs_human` ([holds](task-holds.md#human-tasks)). The task lists filter by the same rule [written in SQL](task-lists.md#a-state-is-a-sql-condition): change both together.

`blocked` stays in the published API, though the UI shows such a task as ready with what holds it.

## What a run reports

A run tells its task what it does through `TaskStatusSteps.report` (`sdk/src/fact/sdk/task_status.py`), which runs the `report_status` control activity. `fact.core.tasks.events.report` maps each event to writes. The framework sends them, so a project's workflow needs no reporting code.

| Event | Sent | What the task gets |
| --- | --- | --- |
| `run_started` | once the start is recorded | a comment linking the run; status In progress |
| `gate_opened` | when a gate opens | `fact:needs-human`, and a comment with what the gate needs |
| `gate_answered` | when the gate is answered, in fact or on the issue | `fact:needs-human` removed |
| `failed_asking` | when a run fails with a gate open | `fact:needs-human` again, in case the gate's own report failed, and a comment: the run failed, and the question is answered in fact, with the link |
| `prs_opened` | after a change set's first push | one comment listing the PRs; status In review |
| `merged` | a succeeded run whose change set merged | closed, `fact:needs-human` removed |
| `completed` | a succeeded run with no change set but the tasks it filed | a comment naming them, closed, `fact:needs-human` removed |
| `nothing_to_do` | a run that found nothing to do | a comment with its reason, closed, `fact:needs-human` removed |
| `stopped`, `needs_human`, `pr_opened`, `closed` | the other ends | held ([holds](task-holds.md)) |

Any other `failed` end sends nothing: the scheduler retries it, up to the failure cap.

A planning run's end closes nothing: its task is the one it plans. An AI edit that ends `succeeded` with its PR open sends no `pr_opened`, so nothing holds its task: its person reviews the PR, whose merge or close closes the task. A chat that ends with its [`.fact/` PR](planning.md#a-fact-change) open sends none either. Waiting for a review sends no gate event, because nobody answers it as a gate.

An end that holds or closes the task is reported before the run's row is finished ([run lifecycle](run-lifecycle.md#what-the-end-says-to-the-task)).

### Reporting never fails a run

`report` logs a failed activity and goes on. Comments and labels are bookkeeping, and a tracker outage must not fail code work that is fine. A stop that canceled the report still stops the run.

Each comment ends with a hidden marker, `<!-- fact:run:<run id>:<event> -->`, and is not posted when a comment of the App's bot user already holds it. A gate's marker adds its id and `prs_opened` adds its PRs, since a run may have several. A person who types the marker suppresses nothing.

A GitHub rate limit is retried no sooner than its `Retry-After`, else its reset; GitHub answers a secondary one with a 403. A [final refusal](workers.md#refused-calls) is not retried, since it fails the same way each time. 429, 5xx and network errors are retried.

Why the two go together: the activity retries an event whole. Retrying a 403 without markers would post duplicates, and not retrying it drops the event, leaving a held task without its label.

After an issue's write-backs the activity asks the API to hydrate the issue, so the mirror holds what fact wrote when the activity returns. A failed hydrate is only logged: the task sync catches up.

`report_status` skips, with a log line, a project whose `.fact/project.yaml` it cannot find or whose App is not configured. A `project.yaml` that does not parse is a final error.

### Write-backs

A write goes to the repository the key names, with that repository's token, even when it is not the source's own. A key of another source is logged (`task_write_back_skipped`), never an error: bookkeeping must not fail a run.

`close` closes the issue as completed, so the tasks that depend on it count it done. `drop` comments, then closes it as not planned, its labels untouched.

Removing a label the issue lacks is ignored, and GitHub creates a label it does not know.

### Issue status

`advance_status` moves the issue's native status forward only. It reads the current status first and compares ranks, so it never undoes a person's choice. An unknown status name is left alone.

It never raises. The status is only shown to people, so fact decides nothing from it. A repository without native statuses logs `task_status_skipped`; any other failure logs `task_status_failed`.

## Applying a proposal

`apply` (`core/src/fact/core/proposal_apply.py`) writes a [planning](planning.md) proposal through the source's `TaskWriter`, which only GitHub implements. A repeated ref, an unknown one or a cycle is refused.

Tasks are created in dependency order: each after its parent and its blockers, with its labels, then its parent link, its blocked-by links and its status (Backlog when planned, Todo when ready, none for an idea). Edits to existing tasks come after.

Edits add parent and blocked-by links and never remove one. An edited body replaces the old one as given.

The tasks a planning session's proposal closes come next: each gets one comment with its reason, then is closed as not planned or completed ([Planning](planning.md#closing-tasks)).

A proposal that replaces its session's own task closes that task last, as not planned, after a comment linking the tasks created; one that makes it wait links it to each task created as blocked by it ([Planning](planning.md#what-becomes-of-the-sessions-task)).

### Applying twice creates nothing twice

Each created body ends with `<!-- fact:proposed <run id>/<ref> -->`. Another Apply of the run finds the task by its marker, brings its title, body and labels in line, and writes only the links still missing. The marker counts only in an issue the App's bot user wrote.

Marked tasks are found by listing the `fact:planned`, `fact:ready`, `fact:idea` and `type:human` issues, never with the search API, which lags. A task a person stripped of all four labels before a retry is not found, and is created again.

### Labels a proposal may write

A proposal may give a task a `type:*` naming a work type fact defines (or `type:epic`), a `complexity:*` naming a complexity, and any label outside the `fact:*`, `type:*`, `complexity:*` and `priority:*` namespaces.

Every other label, `type:human` included (only the task's `human` field writes it), is dropped and named in `dropped_labels`, logged, and told to the agent or the step. GitHub creates any label it is given, so an invented one would otherwise never fail, and the task would carry a label nothing in fact reads.

An edit may remove any label outside `fact:*` and `priority:*`, so an invented `type:*` can be cleaned up. Labels outside fact's namespaces are not checked against the repository's list.
