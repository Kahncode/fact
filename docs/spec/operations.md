# Operations

What an operator of the factory relies on when something goes wrong: the backups and how a recovery works, the kill
switch, and what is cleaned up. The steps are in the [operating guide](../guides/operate-hosted.md); the monitors are in
[telemetry](telemetry.md).

## Backup and recovery

The factory database is the record and the one store backed up for recovery. Everything else is rebuilt from it, from
GitHub and from the repositories.

| Store | Holds | Backup | Losing it |
| --- | --- | --- | --- |
| Factory database (Supabase) | The registry, access roles, pool tokens, pending instructions, planning drafts, the audit log, runs and their handoff notes, steps, costs and outputs | Daily, kept 7 days | Up to 24 hours of changes, below |
| Temporal's database | Open runs' histories, closed workflows for 14 days, the schedules, the workers' versions | Daily, kept about a week, and never relied on | The runs in flight, which restart |
| Artifacts (Supabase Storage) | Logs, transcripts, saved agent sessions | None | History. A run whose saved session is missing opens a new one |
| The `api` volume | Caches and tools only, once artifacts are in object storage | None | Nothing |

After losing a day of the factory database, tasks come back from GitHub and PR states from the foreman's passes.
Notifications and costs since the backup are lost. A project registered or a pool token created since is redone by hand.

The foreman recreates the schedules, and workers register their versions again.

Storage is durable and nothing in it is needed to go on: a run's work is on its task branch.

Tasks live in GitHub and code in the repositories, so what only the factory holds is annoying to lose, not fatal.

### Temporal's backup is not a recovery path

Temporal's history is stale the moment GitHub moves past it, so replaying an old backup does harm. Every run's work is
already on its task branch. A restore minutes old, after a disk fault, may use one.

### Recovery targets

The targets are lenient before external users: up to 24 hours of the factory database, and no target for the time to
restore.

There is no point-in-time recovery and no copy on a second provider. Both are revisited once the factory holds other
people's data.

Secrets live in Railway and in the operator's password manager. The Railway project is code.

### Runs reconcile between the two databases

Each project's [pass](task-mirror.md#the-foreman) compares its runs in the factory database with Temporal, in both
directions. Either can be restored or lost alone, and the next pass puts them back in step.

A pass acts only on a run or workflow more than 5 minutes old, and only on Temporal's definite "not found", never while
Temporal is out of reach.

**A run open in the database whose workflow Temporal does not have** is recorded `stopped` with reason `lost`, and its
slot is freed. Its task starts again as an upgrade restarts one: a restart (the factory's start, held by a pause and the
budget) with its dependencies overridden, no failure counted, and the new run told that its previous run was lost.

Four runs are not restarted:

- a planning run, whose draft is kept so the person can continue it
- a dry run (a benchmark's, a scoring run): it is only recorded, and a benchmark's fill runs what its point still needs
- a run whose task was closed or dropped meanwhile
- a run that was itself the restart of a lost run, so nothing loops

**An open workflow with no run row** is terminated, except a schedule's `fire_schedule`. Its task, if still ready, is
the scheduler's again.

### A recovery

A recovery restores what was lost, brings the services up and waits until each project had a sync pass, which is due at
once for all of them after a restore. Temporal may come back empty, with only its own namespace: the API registers each
project's again when its runner next asks for a Temporal token.

A drill is done with a person present, never by a run alone.

## Kill switch

Two actions exist for a factory admin when something goes wrong across the factory, such as a bad release or a runaway
loop. They stand beside the narrower pause of a project or a pool.

### Halt

Halt stops anything new from starting, across the factory, in every environment.

While halted, `start_next` starts no task and grants no slot, so a run that asks for one waits.

Every start is refused, with an answer saying the factory is halted and since when: Run now, Plan, a new chat or a
message that resumes a draft, AI edit, a lost run's restart, an upgrade's restarts, scoring runs and benchmark runs.

A scheduled task's fire is recorded and starts once the factory is released.

Runs holding a slot go on, and waits keep polling.

The halt is one stored row with who, when and why, so it survives every restart. Setting it and releasing it each take a
reason, and both are audited.

While the factory is halted every page shows one banner saying so, with Release for a factory admin.

The development scheduler switch is something else: it stops only the scheduler's starts.

### Stop all

Stop all stops every open run gracefully, as Stop does one: checkpoint, handoff note, teardown, with the reason the
person gave. Their tasks are held as a stopped run's.

A run whose stop does not end within `upgrade.stop_limit` can then be terminated with **Terminate at once**.

Stop all changes nothing else, so a person usually halts first.

### Terminate at once

A forced stop ends one run at once, without its stop handling: the workflow is terminated in Temporal, and the API
records the run `stopped` and holds its task, which the terminated workflow cannot do. A planning run's task and a dry
run's are not held, as after their graceful stop.

It writes no handoff note and keeps the workspace. The task's next run gets no note either, since an older one would
describe an older branch.

### Without the UI

Both actions are API routes for a factory admin, and the service token passes too. They work with one `curl` when the UI
is down.

In the UI they are on Admin's **Danger zone** page.

## What is kept and what is cleaned up

The hosted factory keeps rows forever, and deletes a run's logs, transcripts and other artifacts 30 days after it ended
([observability](observability.md#retention)).

Runners remove by themselves what drained versions and ended runs leave on their machine:
[upgrades](upgrades.md#what-a-drained-version-leaves).

A local factory is cleaned by a command, `fact cleanup`, safe to run at any time:

- It works whether or not the factory runs.
- It deletes the artifacts and step logs of every ended run, and the workspaces, containers and volumes those runs left.
  Their database rows stay, so cost history survives.
- It removes pinned checkouts, versions and sandbox images that nothing uses. Images go with the versions that built
  them.
- It never touches an open run, or a container, volume or image that is not fact's.
- `--older-than <duration>` keeps what runs that ended more recently left. No flag changes what is removed.

Docker's build cache is not pruned by `fact cleanup`: its records do not tell fact's builds from others.

A run removes its own workspace, except one that failed or needs a person, which keeps its sandbox for inspection until
a cleanup.

**A runner machine needs nobody.** Nothing on it grows without a bound, and no command has to be run there to clean it:

- On a runner whose Docker is [rootless](connecting-a-runner.md#docker-on-a-linux-server), the daemon is fact's alone,
  so the runner prunes its build cache by itself: what went unused for a week, and the oldest beyond 20 GB, after each
  image build and in each of its cleanup passes. Why a week: the weekly build ignores the cache, so older records are
  never used again. Docker Desktop's cache is never pruned: it is the person's own Docker, which other projects share.
- An installed runner removes a kept sandbox (a run's container and its volume) once no run going on it holds it and it
  has been idle 3 days, deciding alone, with no call to the API. Why 3 days: long enough to look into a failure, short
  enough that a busy runner's disk does not fill.

`fact reset` wipes all of a local factory's data to start from scratch. It refuses while `fact dev` runs.

A local Temporal keeps closed histories 30 days by default, the hosted one 14.
