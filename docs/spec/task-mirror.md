# Task mirror

The task mirror is fact's own copy of its projects' tasks, in the factory database. This page covers what it holds and how it stays in step with the tracker. Who reads it to start work is in [Scheduling](scheduling.md).

The mirror is a cache, never the truth. fact picks and shows tasks from it, and re-reads a task before acting on it. The tracker always wins.

Why: listing GitHub each time the scheduler looked took 47 seconds for 44 ready issues, about six calls per issue in sequence, and grew with the backlog. With the mirror, picking is one query and the UI shows tasks without calling GitHub.

## What it holds

- A full row for every issue carrying a `fact:*` label in a project's task repositories: what fact reads of it, its relations, its stored effective priority and what it waits on.
- A minimal row (state and close reason) for each issue one of them references as parent, blocker, sub-issue or dependency.
- A row for each internal task, which is that task's truth and not a cache.

A full row keeps the task's body, read in the same requests as the rest. Internal tasks need it, and a task's page can show it without a tracker call.

Runs reference their task's row. A row a run references is never deleted: it stays, closed, when its source no longer has it. Why: [history is never unlinked or deleted](../adr/2026-12-02-history-is-never-unlinked-or-deleted.md).

The mirror and its sync do not depend on the tracker. Linear plugs into the same tables through its own changes, relations and webhooks.

## Task mirror and task sync

Webhooks are the main way in. The sync job is a slow backstop that eventually recovers everything.

### Webhooks

Issue events hydrate the issues they name, then call `start_next`: `issues` (including `deleted` and `transferred`), `label`, `sub_issues` and `issue_dependencies`.

`sub_issues` and `issue_dependencies` name both issues, and both are read. A transferred issue leaves the mirror under its old key and is read under its new one. A label deleted or renamed re-reads the mirrored issues that carried it.

`pull_request` `closed` records at once how the PR of a finished run ended (merged, or closed unmerged), with what follows from it: its task closes, its notifications resolve, its AI edit's chat is settled. No workflow is left to hear it, and the sync pass, which does the same, can be an hour away.

How a delivery is verified is in [GitHub](github.md#webhooks).

### Write-through

Every write-back fact makes (labels, closing, holds) updates the mirror in the same activity once the tracker accepts it. A merged run then closes its task and frees its dependents at once. A later webhook or sync confirms or overwrites it.

### Hydrate

A task is re-read from the tracker, with its relations, before every start and when a person opens it or acts on it in the UI.

A task GitHub confirms deleted leaves the mirror, unless a run references it: that row stays, closed `deleted`.

### The sync job

The sync job is a service that is always on. It runs the full pass on its interval, and the [first sync](#the-first-sync) of a project when one is asked for. It is part of the API package, not of the CLI: the `fact` command is for a development machine and never runs in the cloud.

Hosted, a full pass starts every hour and stops after 55 minutes. Locally, `fact dev` runs the same service with a pass every 2 minutes and a short time box.

Two full passes never overlap, not even while a deploy replaces the service: a pass holds a lease in the database. When the last pass started, and whether it ended, are kept there too. After a restart, the next pass is still due an hour after the last one started, and one that was cut starts again at once. Why: the factory deploys every hour, so a pass cut each time would never reach its last phases.

Why always on and not a cron: nothing can ask anything of a cron between two passes, so a new project waited up to an hour for its tasks. An idle service costs a few dollars a month.

Each full pass:

1. **Changes.** For each task repository, it lists the issues changed since the repository's cursor, upserts those with a `fact:*` label and the rows they reference, deletes the rows whose label went, then moves the cursor.
2. **Crawl.** Every 24 hours (`task_sync.crawl_interval_seconds`) it starts a lap that lists each task repository whole, over as many passes as it takes, and reads each labeled issue that has no full row.
3. **Hydrate.** It re-reads the relations, state and existence of mirrored rows, the least recently read first, until its time box. A closed row is due only once a day.
4. **`start_next`** for every pool.

**Why the crawl.** The changes see only what changed, and the hydrate phase only rows the mirror has. A task the mirror lost (a restored backup, a bug, a repository registered again) would stay lost.

A repository never crawled starts its lap at once. The crawl only adds and updates, never deletes.

Rows the crawl had to add after a repository's first lap are logged as `task_sync_crawl_drift` at error level. There is no notification: the sync's error log is the signal. An admin can ask for a lap at the next pass.

**Why the hydrate phase.** GitHub does not bump `updated_at` when a blocked-by link or a sub-issue is added, so a listing by date cannot see relations. A deleted issue leaves no trace in the listing either.

Why closed rows only daily: the mirror keeps every closed task, so reading them as often as open ones grows each pass with the history. A closed task that changes or is reopened is still read at once, by its webhook or the changes phase.

A row the hydrate batch did not return is read again alone. Only an issue GitHub confirms is gone, or moved to another key, leaves the mirror; one a run references stays, closed `deleted` or `transferred`.

The hydrate phase never discovers or demotes a row. It also frees the slots held by runs that ended.

A project whose config could not be read keeps the task repositories it last synced, so a failed read is not taken for a repository nobody syncs.

### The first sync

A project going live whose tasks are in an external tracker is synced at once, alone, without waiting for the next pass: its issues and their relations, then `start_next` for its pool. It is the same however the project went live: created on a home already set up, a push, or a sync pass.

A project with fact's own tasks has no first sync. Why: those tasks live in the factory database, so there is nothing to read from anywhere.

A project's [schedule files](scheduled-tasks.md#the-mirror-row) are not part of it, whatever its tracker: going live reads them itself, as a push does.

Its ready tasks may start as soon as they are read, when a runner is connected. Why: `fact:ready` is already the approval, and a person who has just added a project expects to see it work, not an empty page for up to an hour.

It never runs in the API. Why: a large repository takes long to read, and long work in the API's event loop starves its requests.

Going live records on such a project, in the same transaction, that its sync is requested. The sync job looks for requests every few seconds.

The request is cleared only once the project was read whole, by its first sync or by a full pass. A restart, a failure or a low rate budget leaves it, and the sync job goes on from the repository's cursor, waiting longer after each failure.

Why the database and not a call to the sync job: a call fails while the service restarts, which every deploy makes it do, and would need the request saved anyway to survive. It would save only the few seconds. It does not go through Temporal either, since the sync job is what repairs the factory after Temporal is lost.

First syncs run beside a full pass, one project at a time. A full pass skips a project whose first sync is running, so the two never read one repository together. Why: behind a full pass, a new project could wait 55 minutes.

Until the request is cleared, the project's [Tasks tab](ui-tasks.md#tasks) says that its tasks are being read.

### Resync

A resync resets one repository's cursor and clears when its relations were last read. It is an admin action. Registering a repository starts it with no cursor, so its first sync reads it whole.

There is no scheduled full reconcile.

## Rate limits

GitHub limits each App installation on its own: 5,000 REST requests an hour, more with many repositories or users, and a separate points budget for GraphQL. Every customer brings its own budget, so scale needs no paid tier.

The sync skips an installation whose remaining budget is under a floor until its reset, and paces its requests against GitHub's secondary limits.

Every poll uses conditional requests. One answered `304` costs nothing, and neither does a webhook.
