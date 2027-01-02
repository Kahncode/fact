# Task mirror and task sync

fact's copy of its projects' tasks in the database, what it computes from them, and how it is kept current. The pages
and routes that read it are in [task lists](task-lists.md).

## What the mirror holds

The `tasks` table holds a full row for every issue carrying a `fact:*` label in a project's task repository, every
scheduled task, and every internal task fact created. An issue a full row references gets a minimal row: its state and
close reason, no body.

For an issue the mirror is a cache that GitHub always overrides. For an [internal task](internal-tasks.md) the row is
the task's truth.

A full row keeps the body, so a task's page never waits on the tracker. It also stores what fact computes: `waiting_on`,
`gated_by` (its nearest ancestor not marked ready), `waits_on_open` and `waits_on_sub_issues` (what a query cannot read
of the `waiting_on` list), `waits_on_hidden` (a [hidden link](#hidden-links)), the issue's trust, and why it was last
held.

`task_cursors` holds one row per task repository: how far its changes are read, the ETag of that read, the place of its
[comparison](#comparison) and when the last one ended, and the rate budgets last seen.

`tasks_to_read` is the [to-read list](#the-to-read-list), one row per issue to read again.

`runs.task_id` points a run at its task's row. It is set at the start when the row exists, and by every save of the row
for runs not linked yet.

`task_links` holds what each task names, one row per link: the task, the key named and what the link is (`parent`,
`sub_issue`, `blocker`, `depends_on`). "What does this task name" reads its primary key, and "who names this task" the
index `ix_task_links_named_key_lower` on `lower(named_key)`, in Postgres and SQLite alike (`fact.api.mirror.links`). A
minimal row keeps its links too, but only a full row's keep another row in the mirror. The links go with their task's
row (`ON DELETE CASCADE`), so an earlier version's API, which does not know the table, can still delete one.

On the model, `sub_issues`, `blockers` and `depends_on` read and write the links, and setting `parent` keeps its link.
They are loaded only when asked for (`load_links`); using them unread raises.

The `sub_issues`, `blockers`, `depends_on`, `depth` and `effective_priority` columns of `tasks` are unused. Tasks
written before `task_links` existed get their links when they are next read, as a missing link counts as a difference;
until then nothing sees what they name.

## Deleting a row

A row leaves the mirror only through `store.remove` or `store.delete` (`api/src/fact/api/mirror/store.py`).

- `remove` is for a task its source no longer has. A row no run references is deleted; one a run references stays,
  closed as `deleted` or `transferred`.
- `delete` is for a row the mirror alone has no use for. The database refuses it while a run references the row.

Nothing ever sets `runs.task_id` to NULL. Why: [History is never unlinked or
deleted](../adr/2026-12-02-history-is-never-unlinked-or-deleted.md).

## What is computed

What blocks a task (`waiting_on`, `gated_by` and the `waits_on_*`) is recomputed in the transaction that changes it or a
task it is linked to, so the two never disagree. Nothing recomputes or reads the whole mirror: it keeps every closed
task of every project, and doing so was once most of the hosted database's egress.

Every writer goes through `settle` (`api/src/fact/api/mirror/derived.py`): a save of issues read from GitHub directly,
the others (an internal task, a project's schedule files, what the sync's actions wrote, a project's deletion) through
`refresh`, given the keys they changed. It does two things:

- It applies the rules (`fact.api.mirror.compute`) to the rows the change can move (`fact.api.mirror.affected`): the
  changed rows and their descendants (a task inherits its ancestors' blockers and `Depends on`), the rows naming one of
  them as a blocker or in `Depends on` with their descendants, and those naming it as a sub-issue. Their ancestors and
  what they name are read too, as the rules read their states.
- It drops the minimal rows whose last reference went, unless a run uses them.

The rules are the [GitHub source's](task-sources.md): own blockers and `Depends on` lines, open sub-issues, and every
ancestor's blockers and `Depends on` lines. A dependency the mirror lacks or has not read yet is not done.

Every row read for it is locked until the commit (`FOR NO KEY UPDATE`, in key order; on SQLite, its one write lock). Of
two writers changing linked tasks, the second waits and computes from what the first left. Why: with no whole recompute
behind it, a blocker closed while another transaction links a task to it would leave that task waiting for good.

The scheduler and the Tasks page read only the rows they need too ([scheduler](scheduler.md#candidates)), and a lookup
by key compares `lower(key)`, which the index `ix_tasks_key_lower` serves.

## Saving issues

`save_issues` (`api/src/fact/api/mirror_writes/save.py`) writes issues read from GitHub, one or a batch: a hydrate, a
write-through, the to-read list and the comparison all use it.

- It reads the batch's rows, the rows they name and the batch's links in a few queries, however large the batch, and
  writes only the rows and links that differ.
- What it wrote is marked as read (`synced_at`) in one statement. A hydrate marks an unchanged row too, so a task's page
  knows how fresh it is; the list and the comparison write nothing for one.
- It reads no body. A body is written when the issue's `updated_at` moved. GitHub's time counts whole seconds, so a row
  last read within 2 seconds of it may miss an edit: its body is compared in the database, and written if it differs.
- A row read from GitHub after the batch was asked for is left as it is. Two reads may be saved in the other order than
  they were made, and a page of the comparison takes seconds to judge.
- An issue named for the first time in a `Depends on` goes on the to-read list, as nothing told its state.
- It settles what the change moves, and returns the fields that differed and the projects where something the scheduler
  reads changed. The caller commits once, so a failure leaves neither the change nor half of its effects.

### Hidden links

An issue is read with a token that also reaches the other projects' task repositories of the same App installation ([the
links token](github.md#tokens)), so a link into one of them is followed even when it is private. Those repositories are
the rows of `task_cursors` (`fact.api.mirror.repos.link_repos`): one query, where reading every project's config would
cost a GitHub read each. A repository not compared yet has no row, so a link into it reads as hidden until then. The
task waits meanwhile, but is [held](#actions) for it only once the link was read again with that repository in reach.

A link GitHub shows an issue has, but not what it names, is *hidden*. It is read (`fact.api.mirror.issue`) from:

- a null node among the blockers (`hidden_blocker`) or the sub-issues (`hidden_sub_issue`);
- `issueDependenciesSummary.totalBlockedBy`, open and closed blockers, higher than the blockers returned
  (`hidden_blocker`). It is not compared when the issue has more than the 100 blockers of the page read.

`waits_on_hidden` is computed from them with the rest of what blocks a task: the issue has one, or an ancestor has a
hidden blocker (an ancestor's sub-issues never hold it). No key can name the link, so it stands beside `waiting_on` and
blocks the task as a dependency not done does, for the scheduler and Run now alike.

Nothing tells when the link's repository comes within reach, so each pass [reads the task again](#what-no-event-tells).
Once the link is gone or readable, the task no longer waits on it. The `fact:needs-human` label stays until a person
removes it, as every hold's does.

**What cannot be noticed.** A hidden parent looks like no parent: GitHub counts none, so its label gates nothing. A
parent in the repository of a project read for the first time after the task gates it from the next daily
[comparison](#comparison). A hidden blocker GitHub also leaves out of its count looks like none, and so does a hidden
sub-issue left out of the list instead of null.

## Hydrating one task

`POST /tasks/{key}/hydrate` re-reads one issue with its parent, sub-issues and blocked-by links in one GraphQL query and
[saves](#saving-issues) it. An issue GitHub no longer has leaves the mirror.

Hydrating is also what the scheduler's re-read of a candidate and a person's actions on a task do. When it changes what
the scheduler reads (project, state, labels, `waiting_on`, `gated_by`, priority, trust), it fills the project's pools: a
merged run frees its dependents at once.

A hydrate that meets another writer of the same rows reads the issue again and writes it over theirs, at most 3 times in
all, then fails. That writer is the sync inserting the same new row (an `IntegrityError`) or, on Postgres, writing the
same rows in another order (a deadlock, SQLSTATE `40P01`, which Postgres ends one of the two transactions on). Both are
*write conflicts* (`fact.api.mirror.conflicts`); any other database error, a lost connection included, is raised at
once.

**A person's action whose hydrate fails.** What a person does on a task is on GitHub before the hydrate reads it back: a
change of labels (`PATCH .../labels`), Mark ready, Release (Done on a human task), Drop, the answer to a failed run's
gate and a committed plan's ending. Each calls `write_through` (`api/src/fact/api/write_through.py`) with what it wrote.
If the read fails, `write_change` (`api/src/fact/api/mirror_writes/change_write.py`) writes the change to the row
itself, in one transaction: its labels, and for a closed issue its state and close reason. As when a read issue is
saved, a hold that is gone resolves the task's `task_held`, a triaged task its `task_filed`, and what waited on a task
closed as completed is freed. It puts the issue on the to-read list for the rest, and the project's ready tasks are
offered, as after a hydrate. A plan's ending that wrote nothing only lists the issue. Why: the page reads the row, so it
would show the old state again right after the API answered that it saved the new one. A human task the closing makes
due gets its `task_held` from the next read or the sync's sweep.

The worker never touches the database. It calls this route after its write-backs.

## The to-read list

Whatever learns that an issue may have changed puts its key on `tasks_to_read` (`fact.api.mirror.to_read`), in the
transaction that records how it learnt it: an issue webhook with its delivery, the changes phase with its cursor, the
comparison with its place, a [person's action whose hydrate failed](#hydrating-one-task) with the row it writes.
`read_repo` (`fact.api.sync.read_list`) reads it, for all of these:

- the API, after it answered an issue webhook, for the repositories the event names;
- the foreman, every 5 seconds, whatever is due: what a restart or a failure left;
- a pass, before its actions, and a first sync, before it ends.

It reads up to 100 issues of one repository in one GraphQL query, with no transaction open while GitHub answers, then
saves them and takes them off the list in one transaction. After each batch the pools of the projects it changed are
filled; a pass leaves that to its last phase.

**Added again.** A row carries a `mark`, new at each addition. An issue is taken off only while its mark is the one the
reader took, so one added again meanwhile stays, and is read once more.

**One batch per repository at a time.** A reader holds the repository's row of `sync_leases`, `to_read:<hash of its
name>`, for one batch. Whoever finds it held leaves. Its holder looks at the list again after releasing it, so an issue
added meanwhile waits for nobody. A burst of webhooks is thus read in a few batches.

**Failures.** A failed read puts its issues off by 30 seconds, doubled at each failure, at most an hour, and ends the
reading of that repository until the next look. Adding the issue again makes it due at once. An issue that failed 3
times is read alone, so it holds no other back.

**Rate budget.** The foreman leaves a repository whose GraphQL budget is under `task_sync.rate_floor`. The API reads
after a webhook whatever is left of it.

**Gone.** An issue a batch did not return is read again alone, and leaves the mirror only when GitHub confirms it is
gone or moved to another key. A repository the token cannot see is a failed read, not its issues gone.

**Not followed.** An issue in no project's task repository that no task names is taken off unread. The webhook does not
check it, as that reads the projects' configs. A pass does not read them: it knows who syncs a repository from
`projects.task_repo`.

**Conflicts.** A batch that meets a write conflict is saved again, 3 times in all, then issue by issue, each 3 times. An
issue that conflicts even so is logged as `tasks_to_read_conflict` and put off.

## The foreman

`python -m fact.api.foreman` is the service that stays up (`api/src/fact/api/foreman/service.py`). It gives each project
a pass of its own (`fact.api.foreman.project_pass`), which reads that project's rows alone, with the few its tasks name.

A pass runs the task sync (`fact.api.sync`), the reading, then closes and restarts runs, ends the [gate
chats](gate-and-results-chats.md#how-a-gates-chat-ends) whose gate waits no more, and starts the next runs. The foreman
uses the sync, never the other way: a start by hand runs the sync too, to [catch a quiet project up](#quiet-projects),
so the sync imports nothing that starts a run. An import-linter contract in `pyproject.toml` holds it.

A project keeps on its row when it is due (`projects.sync_due_at`, indexed; none means at once). Taking a project sets
its next pass an hour after this one's start (`foreman.interval_seconds`), give or take up to 8% of it at random
(`foreman.interval_jitter`), so projects due together drift apart.

The foreman passes over 3 projects at once (`foreman.passes_at_once`), the one due the longest first. A project going
live, or one no pass ever read, comes before all others and has 3 places of its own, so it never waits for the others'
passes. A pass has 10 minutes (`foreman.max_seconds`).

A project never gets two passes at once, even while a deploy runs two instances. A pass holds its project (`sync_holder`
and `sync_expires_at` on the row, `fact.api.sync.hold`), taken in one `UPDATE ... WHERE` it is free or its hold expired.
The hold is renewed every 20 seconds and expires 90 seconds after its holder stopped renewing it; the project is then
due.

How a pass ends decides when the project is due next:

| The pass | The project is due |
| --- | --- |
| ends | at the time set at its start |
| is cut by its time box or by a stop of the foreman | at once |
| dies with its process | once its hold expires |
| raises | at the time set at its start, the error logged at error level, so reported |
| fails a first sync | after the [growing wait](#the-first-sync) |

A failing or slow project therefore takes one place and delays no other.

Every 5 seconds (`foreman.look_seconds`), and as soon as a pass ends, the foreman looks for work in one query
(`fact.api.sync.due.look`): whether a project is due, an issue is left on the [to-read list](#the-to-read-list), which
it then reads beside the passes, or a check on people's devices, which it has the API do ([On a
device](gates-and-notifications.md#on-a-device)). Finding nothing, it locks and writes nothing. Each pass that ends asks
for a check of its project's people.

On SIGTERM, SIGINT, Windows' SIGBREAK or `fact dev`'s stop file, the time boxes pass at once, so each phase ends at its
next check; what is still running 10 seconds later is cancelled.

`fact dev` runs the foreman with a pass every 10 minutes and a box of 60 seconds (`foreman.dev_interval_seconds`,
`foreman.dev_max_seconds`, passed as `--interval-seconds` and `--max-seconds`). `--once` gives every project that is not
quiet one pass now, due or not, and exits, with 1 when another process was passing over one.

Work about no project runs once a day on its own (`fact.api.sync.daily`): the old webhook deliveries are deleted, then
the day-old [uploads](artifacts-and-streams.md#retention) no message sent, then, on the hosted factory, the files of
runs that ended over 30 days ago, every project's, a quiet one's too ([retention](artifacts-and-streams.md#retention)).
The `daily` row of `sync_leases` keeps when it last ran, so of two instances one does it. The table's other rows are the
to-read list's leases; its `ended_at` and `check_in_id`, and `projects.first_sync_retry_at`, are unused.

The time box is checked between pages and batches, so a pass may overrun it by one request. The project's next pass goes
on from what it did not reach. A failing step is logged and the pass goes on.

The pass commits before it waits on GitHub and after each action, so it never holds SQLite's write lock, or Postgres's
row locks, over a network call.

A write conflict with the webhook or a hydrate never ends the pass. A project's schedule files, a changes or comparison
page, or the sweep, that meets one is rolled back and left for the next pass. What an action wrote on GitHub and cannot
save is read by the next pass, as its issue changed. Any other database error ends the pass.

A repository whose last seen rate budget is under `task_sync.rate_floor` (500) is skipped until that budget resets.
Budgets are kept on the cursor, so the next pass knows them.

A project whose config cannot be read keeps the task repository last read from it. A failed read is not a project that
stopped syncing, so nothing is demoted, dropped or held for it.

`projects.task_repo` keeps that repository, so a pass knows which other project reads an issue its tasks name without
reading that project's config. Of the projects sharing a task repository, the first awake one by name reads it in its
pass.

Until a project's own pass or catch-up first reads its config, `task_repo` is NULL, and a paused project's may stay so.
Other passes then take the repositories of its full rows in the mirror as its own, so its tasks stay full and stay its
own. While an awake project's is NULL, no task is held for an issue no project syncs.

### The first sync

Going live records `first_sync_requested_at` on a project whose tasks are GitHub issues, in the transaction that makes
it active (`fact.api.onboarding_activation.activate`). A project with fact's own tasks gets none.

The project is due at once, ahead of all others, and its first sync is its first pass (`fact.api.sync.first_sync_run`).
In place of the pass's changes, comparison and to-read phases, it is a [comparison](#comparison) of the repository's
open tasks, then its changes since the comparison started, then what is on the to-read list for it. It then clears the
request and, as any pass, fills the project's pools. Closed tasks are not imported: the cursor of the changes starts
when the first comparison did. One the time box cut goes on at once in the next pass.

A comparison that ended after the request counts, so the repository is not listed twice.

A GitHub failure, an error or the rate floor leaves the request and makes the project due again after 30 seconds,
doubled at each failure, at most 30 minutes (`first_sync_failures` on the project counts them). The comparison and the
changes keep their place on the cursor, so the next attempt, after a restart too, goes on from there.

`ProjectOut.first_sync_requested` says whether the request is still there. Until it is cleared, the Tasks tab says
"Reading tasks from GitHub…" in every view, in place of its empty state or above the tasks already read. The hints of
the tasks read and of the project refresh the tab within 30 seconds, and the task lists are read once more when the
request goes, so it updates without a reload (`web/src/lib/reading-tasks.ts`).

### Phases

A pass runs these over its project, the first 8 being the task sync (`fact.api.sync.run`):

1. **Schedules**: its `.fact/schedules/`, then Temporal's Schedules ([internal tasks](internal-tasks.md)).
2. **Changes**: the issues updated since the cursor.
3. **Comparison**: each repository's open tasks, once a day.
4. **To-read list**: what the phases before put on it, with the issues [no event tells about](#what-no-event-tells).
5. **Actions**: finished parents closed; tasks held.
6. **Pull requests**: the change sets finished runs left open, the backstop of the `pull_request` `closed` webhook.
7. **Access**: people's roles older than their limit ([auth](auth.md)).
8. **Sweep**: notifications that no longer apply, default branch checks, project problems, slots ended runs still hold.
9. **Runs**: the database and Temporal brought in step, both ways.
10. **Starts**: its due benchmark fill, its comparisons whose runs are all done, its due experiment analyses (no fill or
    due analysis while it is paused), the [analyses](experiments-and-benchmarks.md#analysis) whose runs are all scored,
    then `start_next` for its pools and those of any other project whose tasks an issue it read moved.

An onboarding project has no tasks to read; its pass makes it live once its `.fact/` is valid
([onboarding](onboarding.md)).

### Quiet projects

A [quiet project](scheduler.md#a-quiet-project) is never due, however old its time: its config, schedules, access rows,
branch checks and problems are not read, and no notification of its is added or resolved. A [problem of its
runners](project-problems.md#stored-as-notifications) left open is resolved as it falls quiet, not by a pass. Resuming
it makes it due at once.

What another project needs is still read. A task repository both use is read in the awake one's pass. An issue in a
quiet project's repository is read again in the pass of an awake project whose task names it as its parent, sub-issue or
dependency, as that task waits on its state. A repository only quiet projects read is known, so nothing waiting on it is
held as unreadable, but it is neither read nor acted on.

A catch-up is one sync pass over the quiet project (`fact.api.sync.catch_up`), which closes and starts no run. It holds
the project like any other, and leaves it due, so it gets a whole pass as soon as it wakes.

### Changes

The listing is read from `since` in REST, oldest update first, and the cursor is saved after each page. The first page
is asked with the ETag of the last read, so an unchanged repository costs one `304`.

The cursor is inclusive: the issue at the boundary is read once more after a change. An exclusive one could miss an
issue updated later in the same second.

Nothing is taken from the listing but the keys. An issue that is a task, or that the mirror follows (a PR a task depends
on too), goes on the to-read list in the transaction that moves the cursor. A closed task reopened without its webhook
comes back this way.

A repository without a cursor is left to its first comparison, which sets it: read from the beginning, the changes would
import its whole history.

### Comparison

Once a day (`COMPARE_EVERY` in `api/src/fact/api/sync/compare.py`), a repository's open `fact:*` issues are listed with
their relations in GraphQL, 100 a page, the oldest first, and [saved](#saving-issues) where they differ. The query names
the repository's `fact:*` labels, read first, so its other issues cost nothing.

It exists because GitHub does not change an issue's `updated_at` when a sub-issue or a blocked-by link is added, a
deleted issue leaves no trace, and a row lost to a restored backup or a bug would never come back.

A task open in the mirror, created in the span a page covers, that the page does not hold goes on the to-read list,
whose reader finds it closed, unlabeled, moved or gone. The comparison itself removes nothing.

Each page is saved with the comparison's place on the cursor (GitHub's page cursor and the creation of the last issue
listed). A time box or a restart in the middle leaves the next pass where it stopped, and one going on for a day starts
again. The repository compared the longest ago goes first. A comparison that finds nothing writes its cursor and no
task.

Each correction is logged as `task_sync_corrected` with the task and the fields that differed (`missing` for a task the
mirror lacked, `deleted` or `transferred` for one gone). It is the mirror's drift monitor. A repository's first
comparison logs none, as everything is new. `task_sync_compared` sums each one up.

An admin asks for one at the next pass with `POST /projects/{project}/task-comparison`.

### What no event tells

Each pass puts on the to-read list, from the mirror alone and never a closed task (`fact.api.sync.unannounced`):

- every open ready issue whose trust is undecided;
- every open task with a [hidden link](#hidden-links) of its own;
- an issue whose state was never read;
- an open issue that one of its project's tasks names in a repository no awake project syncs, as the task waits on its
  state;
- a task of its project left open in a repository the project's config no longer names, which then stops being one.

### Actions

Each action reads its candidates alone, by a query on what their rows store, with the ancestors and sub-issues it needs.
It holds no transaction open while GitHub answers.

- A ready parent without a work type, under ready ancestors and with nothing left to wait on, gets a comment and is
  closed as completed.
- A ready task whose parent or dependency is in a repository no project syncs is held: fact cannot know that issue is
  done. Nothing is held for it while the project's own config cannot be read, or while another awake project's was never
  read. It is held once per reference, so a task a person released is not held again at the next pass.
- A ready task waiting on a [hidden link](#hidden-links) is held through the same hold, once (`held_for` is `hidden`),
  with a comment that says a blocker is in a repository fact cannot see, without naming it, and how to release the task.
  A task no longer waiting on one forgets it, so a later one holds it again. Only a pass that read the link again holds
  for it: every active project's `task_repo` had its `task_cursors` row before the to-read list was read
  (`repos.links_reach_all`), and neither the task nor an ancestor is still on that list (the time box, the rate floor or
  a failed read left it). A first sync never does, as it does not list such a task again. Why: the link may be into a
  repository just registered, and the label stays until a person removes it.
- A ready issue whose text is not trusted is held ([trust](task-holds.md#only-trusted-text-runs)).

### Pull requests

Once a run's workflow has closed, nothing records its change set again. Each pass reads the PRs of every finished run
whose change set is open, whatever the run's outcome, and records it `merged` or `closed` once none is open. One naming
a repository that is none of the project's [confirmed](projects.md#a-repository-is-confirmed-once) ones is skipped.

### Runs that ended without saying so

Recording a run's end is best effort, so a lost write would leave its row open and holding a slot. Temporal is the truth
for whether a run is still going.

Each run open in the database and created over 5 minutes ago is looked up in Temporal. The grace leaves alone a run
whose start or end is still on its way.

| Temporal says | The run is recorded |
| --- | --- |
| completed | `finished`, with its result's outcome and outputs, at its close time. A change set the API would [refuse](api.md#outputs) is left out |
| failed, terminated, timed out or canceled | `stopped`, its task held as after a forced stop |
| not found | `stopped`, reason `lost` |
| anything else | unchanged |

Each recorded end then does what any run's end does in the [scheduler](scheduler.md). The task comments the run missed
are not sent again, and it sends no run-end notification.

### Lost and orphan runs

The database is the record and Temporal is derived from it. The two disagree after one of them was lost or restored from
an older backup.

A lost run's task is not held. It is started again once, as a [restart](scheduler.md#slots) with dependencies
overridden, which a pool's pause and the project's budget hold, and the new run gets a handoff note naming the lost one
and saying its pushed work is on the branch.

Four are not started again: a planning run, whose draft is kept in Chats; a dry run (a benchmark's or a scoring run), as
a restart is a live run that may push and open a PR; a task that was closed or dropped; and a run that was itself a lost
run's restart, whose task is held so that nothing loops.

The reverse is an open workflow over 5 minutes old that no run row holds. It is terminated with the reason `orphan: no
run in the factory database`. The `fire_schedule` workflows have no run row and are never terminated.

## GitHub webhooks

`POST /github/webhook` takes the App's deliveries when `github_webhooks` is on. A delivery must carry a valid HMAC
signature of `github_webhook_secret`.

A delivery about a repository only [quiet projects](scheduler.md#a-quiet-project) use is answered and dropped, with
nothing stored ([GitHub](github.md#webhooks)). For any other, the delivery's id is committed first, with the issues an
issue event names on the [to-read list](#the-to-read-list), then the answer is sent and the delivery handled. A restart
after the answer therefore loses no issue. GitHub waits 10 seconds at most, and handling can take longer. A repeated id
does nothing; a delivery whose handling failed is forgotten, so its redelivery is handled. Ids older than 30 days are
deleted once a day.

| Event | Effect |
| --- | --- |
| An issue, its sub-issues or its dependencies | the issues named go on the to-read list, which is read at once, and their pools are filled; one transferred leaves under its old key |
| A label renamed or deleted | the mirrored issues carrying it go on the to-read list |
| A review, a comment, a completed check suite, a PR pushed to or closed | `github_event` is signaled to each open run of that PR or issue |
| A PR closed (merged or not) | the open change sets of finished runs holding it are read and their end recorded, as the pull requests phase does (`fact.api.webhooks.change_set_ends`) |
| A push to a home's default branch or a base's ref | its head is recorded for the worker ([workflow versions](workflow-versions.md)); an onboarding project it moved goes live if its `.fact/` is valid now ([onboarding](onboarding.md)), and an active one whose home's `.fact/` it may have changed reads its schedule files again ([internal tasks](internal-tasks.md#reading-the-files)) |
| Checks, statuses and pushes on a default branch | its checks are read again |
| Members and teams | roles are read again ([auth](auth.md)) |

Nothing acts on a payload: it only says what to read again from GitHub. A lost delivery therefore only delays work.

In the workflow, the signal raises a counter for that PR or issue, and a wait compares it with the value at its own
start. A counter needs no reset, and an old event never wakes a later wait.

Each wait has one poll interval, whether webhooks are on or off: 30 seconds for CI, 60 for reviews and answers. A
webhook only wakes it sooner. A slower interval with webhooks on would make a lost delivery costly and save little: a
poll is one short activity whose GitHub reads are mostly `304`.
