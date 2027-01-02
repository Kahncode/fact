# Task mirror

The task mirror is fact's own copy of its projects' tasks, in the factory database. This page covers what it holds and
how it stays in step with the tracker. Who reads it to start work is in [Scheduling](scheduling.md).

The mirror is a cache, never the truth. fact picks and shows tasks from it, and re-reads a task before acting on it. The
tracker always wins.

Why: listing GitHub each time the scheduler looked took 47 seconds for 44 ready issues, about six calls per issue in
sequence, and grew with the backlog. With the mirror, picking is one query and the UI shows tasks without calling
GitHub.

## What it holds

- A full row for every issue carrying a `fact:*` label in a project's task repositories: what fact reads of it, its
  relations and what it waits on.
- A minimal row (state and close reason) for each issue one of them references as parent, blocker, sub-issue or
  dependency. It goes with its last reference, unless a run uses it.
- A row for each internal task, which is that task's truth and not a cache.

Links between tasks (parent, blocker, dependency) have a table of their own, indexed both ways. Why: "what waits on this
task" is asked at every change, and a list kept inside each task's row can only be searched by scanning the rows' text.

What blocks a task (an ancestor not ready, a dependency not done) is stored on its row. A change recomputes it for the
changed task and those linked to it, in the transaction that saves the change, so the two never disagree. Nothing
recomputes the whole mirror.

Why stored: the scheduler's pick and the Tasks page filter, count and page by it in one query.

A full row keeps the task's body, read in the same requests as the rest. Internal tasks need it, and a task's page can
show it without a tracker call.

Runs reference their task's row. A row a run references is never deleted: it stays, closed, when its source no longer
has it. Why: [history is never unlinked or deleted](../adr/2026-12-02-history-is-never-unlinked-or-deleted.md).

The mirror and its sync do not depend on the tracker. Linear plugs into the same tables through its own changes,
relations and webhooks.

## Task mirror and task sync

Webhooks keep the mirror current within seconds. Two checks recover what they miss: every hour fact asks the tracker
what changed, and every day it compares the open tasks. The cost follows what changes and what is open, never the
history.

### Webhooks

Issue events put the issues they name on the [to-read list](#the-to-read-list): `issues` (including `deleted` and
`transferred`), `label`, `sub_issues` and `issue_dependencies`.

`sub_issues` and `issue_dependencies` name both issues, and both are read. A transferred issue leaves the mirror under
its old key and is read under its new one. A label deleted or renamed re-reads the mirrored issues that carried it.

`pull_request` `closed` records at once how the PR of a finished run ended (merged, or closed unmerged), with what
follows from it: its task closes, its notifications resolve, its AI edit's chat is settled. No workflow is left to hear
it, and the sync pass, which does the same, can be an hour away.

How a delivery is verified is in [GitHub](github.md#webhooks).

### The to-read list

The to-read list holds the keys of the issues to read again, in the database. Webhooks and the hourly check only add to
it; nothing they carry is taken as the task's state.

- A webhook is answered once its issues are on the list. An issue already on it is not added twice.
- The API reads the list right after the answer, in batches of up to 100 issues of one repository, one batch per
  repository at a time. The foreman reads what is left there, after a restart or a failure.
- Each issue read is compared with its row. Only what differs is written, with what the change moves on other tasks, in
  one transaction. An issue that did not change writes nothing.
- An issue leaves the list once it is saved. One added again while it was being read stays, and is read again.
- `start_next` is then called for each project where something it reads changed.

Why a list: the tracker sends one event per label and per link, so creating a task sends about seven, and a planning
session a few hundred within two minutes. Read one by one, each took about two seconds, and the last waited over five
minutes. A list also survives a restart between the answer and the read, which would otherwise lose the change.

### Write-through

Every write-back fact makes (labels, closing, holds) updates the mirror in the same activity once the tracker accepts
it. A merged run then closes its task and frees its dependents at once. A later webhook or sync confirms or overwrites
it.

### Hydrate

A task is re-read from the tracker, with its relations, before every start and when a person opens it or acts on it in
the UI.

A task GitHub confirms deleted leaves the mirror, unless a run references it: that row stays, closed `deleted`.

### The foreman

The foreman is a service that is always on. It does what no event starts: it runs the task sync, closes and restarts
runs, and starts the next ones. It gives each project a pass every hour, and a new project its [first
sync](#the-first-sync). It is part of the API package, not of the CLI: the `fact` command is for a development machine
and never runs in the cloud.

**Each project has its own time.** A project is due an hour after its last pass started, give or take a few minutes at
random. The service takes the projects that are due, the longest due first, a few at once, and one pass is about one
project alone. There is no pass over every project and no fixed minute.

Why: with many projects, one pass over all of them loads the database and GitHub in a burst, and a slow project holds
back every other. The random part keeps projects that became due together, after a restore or an outage, from staying
together.

Every few seconds the service looks for a project that is due, for issues left on the to-read list and for notifications
to send. That look is one narrow read of indexed columns, and nothing is locked or written unless it finds something.

Locally, without webhooks, `fact dev` runs the same service, and a project is due every 10 minutes.

A project never has two passes at once, not even while a deploy replaces the service: a pass holds its project in the
database until it ends or its holder is gone. When its last pass started is kept there too. A pass that a restart cut
leaves its project due. A pass has a time box, and what it did not reach is read first by the next one, which is due at
once.

Why always on and not a cron: nothing can ask anything of a cron between two runs, so a new project waited up to an hour
for its tasks, and a cron starts every project at the same minute. An idle service costs a few dollars a month.

Why not in the API: it runs as several instances, and long reads starve its requests ([no timers in the
API](scheduling.md#no-timers-in-the-api)).

A project's pass:

1. **Changes.** For each of the project's task repositories, it lists the issues changed since the repository's cursor,
   puts those the mirror follows or that carry a `fact:*` label on the to-read list, then moves the cursor. A closed
   task that is reopened comes back this way.
2. **Comparison**, for each of its repositories not compared for a day. It lists the repository's open `fact:*` issues
   with their relations, and compares them with the mirror's open tasks. A missing or different task is written. A task
   open in the mirror that the tracker did not list goes on the to-read list, which finds it closed, unlabeled, moved or
   gone.
3. **The rest that no event starts** for the project: roles that are too old, PRs and default branch checks whose
   webhook was lost, [runs compared with Temporal](operations.md#runs-reconcile-between-the-two-databases), slots held
   by runs that ended, notifications that became due or no longer apply.
4. **`start_next`** for its pools.

**Why the comparison.** GitHub does not bump `updated_at` when a blocked-by link or a sub-issue is added, and a deleted
issue leaves no trace, so the changes cannot show either. The comparison also brings back a task the mirror lost (a
restored backup, a bug).

A project's comparisons come a day after their last one, so they are spread over the day like the passes.

Why only daily: it matters only for a link or a deletion whose webhook was lost. A task is read again before it starts,
so a missed blocker never starts work early. At worst, a task whose blocker was unlinked waits a day.

A large repository is compared over as many passes as it takes, from where the last one stopped. A repository is
remembered as compared, not each of its tasks, so a comparison that finds nothing writes one row.

Each difference the comparison corrects is logged with the task and the fields, so what the webhooks miss can be
counted.

**A closed task is never read on a schedule.** Its webhook, the changes and a person opening its page read it. Why:
closed tasks are almost all of the mirror and hardly ever change. One deleted at the source stays shown as closed, which
harms nothing.

A task the tracker did not list is read alone. Only an issue GitHub confirms is gone, or moved to another key, leaves
the mirror; one a run references stays, closed `deleted` or `transferred`.

A project whose config could not be read keeps the task repositories it last synced, so a failed read is not taken for a
repository nobody syncs.

### The first sync

A project going live is due at once, ahead of every other. When its tasks are in an external tracker, its first pass is
its first sync: a comparison of its open tasks, then `start_next` for its pools. The cursor of its changes starts when
the comparison did. It is the same however the project went live: created on a home already set up, a push, or a sync
pass.

Tasks closed before the project joined fact are not imported. Why: they are never run again, and reading a long history
would keep a new project waiting.

A project with fact's own tasks has nothing to read. Why: those tasks live in the factory database, so there is nothing
to read from anywhere.

A project's [schedule files](scheduled-tasks.md#the-mirror-row) are not part of it, whatever its tracker: going live
reads them itself, as a push does.

Its ready tasks may start as soon as they are read, when a runner is connected. Why: `fact:ready` is already the
approval, and a person who has just added a project expects to see it work, not an empty page for up to an hour.

Going live marks the project due and its first sync wanted, in the same transaction, so the service finds it at its next
look, within seconds.

The mark is cleared only once the project was read whole. A restart, a failure or a low rate budget leaves it, and the
next pass goes on from where the last one stopped, waiting longer after each failure.

Why the database and not a call to the foreman: a call fails while the service restarts, which every deploy makes it do,
and would need the mark saved anyway to survive. It would save only the few seconds. It does not go through Temporal
either, since the foreman is what repairs the factory after Temporal is lost.

Until the mark is cleared, the project's [Tasks tab](ui-tasks.md#tasks) says that its tasks are being read.

### Resync

An admin can ask for a repository's comparison at the next pass.

## Rate limits

GitHub limits each App installation on its own: 5,000 REST requests an hour, more with many repositories or users, and a
separate points budget for GraphQL. Every customer brings its own budget, so scale needs no paid tier.

The sync skips an installation whose remaining budget is under a floor until its reset, and paces its requests against
GitHub's secondary limits.

Every poll uses conditional requests. One answered `304` costs nothing, and neither does a webhook.
