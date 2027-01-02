# Upgrades

How the hosted factory and a local one move to a new version while runs go on, what makes an upgrade breaking, and what
fact promises not to change. How a run is pinned to its version is in [workflow versions](workflow-versions.md).

Several runs go at once and some wait on people for days, so there is never a moment with no run active. An upgrade
never waits for every run to end, and stopping or starting the factory never loses a run.

Every process can be thrown away at any time. What a run needs lives in Temporal, the database, the artifact store and,
while it computes, the workspace on disk.

## Upgrades

The hosted factory upgrades itself, with nobody at a runner's machine, and never stops all execution. A local factory
follows its own rules, below.

1. **What is green deploys within the hour.** Every hour the newest commit of `main` whose CI is green is deployed,
   unless production already runs it or a later one. A version bump deploys as soon as its CI is green, a patch
   included, without waiting for the hour. How a deploy is chosen and ordered: [Deploys](#deploys), below.

   A deploy updates the API and the foreman, migrations first. `temporal` deploys only when its image changed.

   A `.fact/` change needs no deploy: it is a config version.

   From 1.0 these deploys go to staging, and production deploys only a release a person cuts: [hosting](hosting.md).

2. **Runners follow the API.** Every runner reads the API's version every minute. When it moves, each starts the new
   version next to the one it runs, so no worker runs ahead of the database. A runner's machine only has to be on.

3. **Only workers run two versions.** The API, the UI, the database, Temporal and the foreman always run the newest
   version, and the API stays compatible with the old workers. New runs start on the new version.

   The old version lives on only on the runners, for their projects' runs, [built-in
   workflows](project-config.md#built-in-workflows) included. The factory hosts no worker.

4. **Runs finish on their version.** A run is pinned to the version that started it and never moves to another.
   Computing, waiting for CI or waiting on a person, it goes on there as if nothing had been deployed. Why: [A version
   drains for a day](../adr/2026-12-19-a-version-drains-for-a-day.md).

5. **An old version goes once drained, within a day.** When its last open run ends, its workers stop and [everything it
   left is removed](#what-a-drained-version-leaves).

   `upgrade.drain_limit` (24 hours) counts from when the version stopped being current, for every run alike. A run still
   open on it then is stopped gracefully, reason `upgrade`, with its handoff note, keeping its branch and PR. Its task
   starts again on the current version as a restart, which asks for the review or its question again if it needs to. A
   restart releases the hold the stop added, and is held by a pool's pause and the project's budget like the scheduler's
   runs ([runner pools](runner-pools.md#what-a-pause-holds)). It notifies as the scheduler's runs do, not as a person's
   start.

   The project's own runner does this, through the API: the newest of its runners, once the current version is current
   in the project's namespace. Sooner, the restart would land on the old version again. Each stop is recorded once, so
   two runners of the project, or a runner restarted part way, never stop or start a run twice. A project with no runner
   connected keeps its runs until one connects.

   `upgrade.stop_limit` (10 minutes) bounds that stop. A run that has not shown `stopped` by then is terminated. Its
   task starts again from its pushed branch and PR with no handoff note, since every step that writes has already pushed
   its commits.

   Draining is bounded by time, not by a number of versions. However many versions land meanwhile, each open run keeps
   its full drain limit. A cap on the number would stop runs whenever versions land quickly. It is revisited at 1.0,
   when a cap of two versions may fit the cloud.

6. **A runner that starts on an empty disk catches up.** It fetches and serves the current version and every older one
   that still has open runs of its projects, which then drain as in 4 and 5. Their drain limit still counts from when
   each stopped being current, which is recorded with the version and not in the process.

   Stopping a run gracefully needs that run's own workflow code, so a version is never dropped while it has open runs.

7. **A breaking upgrade stops and restarts every open run**, with nobody involved: [on the hosted
   factory](#on-the-hosted-factory), below. From 1.0 migrations expand, then contract, and nothing stops every run.

### Deploys

Every hour a small service on Railway, `deploy-cron`, looks for a commit to deploy, and starts the `Deploy` workflow
with it only when there is one. A person deploys by hand with the same workflow. It takes a commit, and with none it
deploys the newest green one.

Why Railway times it and not GitHub: GitHub skips most hours of an hourly `schedule`, which ran every 6 hours on
average. Why the deploy stays in the workflow: production's secrets and the one deploy at a time are there.

- Only a commit whose CI ran on `main` and is green is deployed. A push of only docs has no CI, so it deploys nothing.
- A deploy with no commit named never goes back: it does nothing when production runs that commit or a later one.
- A deploy that moves forward applies `.railway/` as of its commit, then deploys the code. Several changes waiting since
  the last deploy are applied together. A deploy that goes back applies none, so an old commit never reverts the
  configuration.
- A deploy destroys only what a merged PR's plan showed. Any other destructive change fails it before anything is
  changed.
- One deploy runs at a time, whoever started it. When another is running or waiting, the hour starts nothing and the
  next hour looks again.
- The hour never tries again a commit whose deploy failed. A newer commit, or a person, does. Otherwise a commit that
  cannot start would disturb the factory every hour.

Why every hour and not every merge: merges come in bursts, and each version costs every runner an install and a worker
to keep while it drains.

Railway deploys nothing by itself on a push, and merging a `.railway/` change applies nothing: it stops no run and
changes nothing hosted until a deploy. Why: the configuration and the code of a commit belong together. Applied ahead, a
change removes what the running version still needs.

### What a drained version leaves

With a version an hour, what each leaves would fill a disk within days. So a runner cleans up after itself, with nobody
at the machine and no access to the factory's database:

- **A drained version** takes with it what only it used: its installed packages, its project versions' checkouts, its
  sandbox images, its tools volumes, its workers' logs, and what the package installer kept for that commit.
- **An ended run** whose workspace was kept for inspection, as it failed or needs a person, loses it after 7 days:
  folder, container and volume.

What a current or draining version, or an open run, uses is never removed, nor anything in Docker that is not fact's. A
removal that fails is logged and tried again. It never holds a run or an upgrade.

Disk use therefore depends on the versions still draining, at most a day's, and not on how many were ever deployed.

## Upgrading while it runs

These rules are the local factory's, under `fact dev`.

### What runs

The factory's own repository is its first project, so the running factory must never be the code an agent is editing. It
runs from a pinned checkout (`fact use <ref>`, `fact dev --pinned`), and agents work only in clones of their own.

A change to fact follows the same classification as a change to any project. CI is the gate: a version whose CI passed
is trusted to start, with no health check of its own.

Temporal starts first and stops last.

There is one API, always from the newest pin. Old workers call it, and every client call to it retries while it
restarts. The scheduler's on or off state is in the database, so a restart keeps it.

There is one runner per worker generation: a factory pin with each project's home commit at the time it started.

The newest generation is current. An older one runs while Temporal reports runs still pinned to any of its versions,
then stops.

After a reboot every generation with open runs starts again, so a run never stalls on a version no worker serves.

### Processes outlive `fact dev`

`fact dev` is a small loop that makes what runs match what should run.

Each process it starts is detached and has a record on disk, with its start time, so a reused process id is never taken
for it.

A restarted `fact dev` adopts the live processes it finds and starts the missing ones, so restarting it touches no
running work.

A lock refuses a second `fact dev` on the same data directory.

Each process watches a stop file, so it can be asked to stop gracefully on every platform. Windows has no such signal
for a detached process.

### An upgrade adds a generation

An upgrade never replaces a generation. It happens when the followed ref moves (`fact dev --follow`, checked every 60
seconds) or after a `fact use` by hand. A new version runs only once a person pinned it or started the follow.

1. The new version is pinned and its environment built. Nothing running is touched.
2. The API restarts from the new pin and runs the database migrations.
3. The new generation's workers start next to the old ones and make its versions current, so new runs start on it.

If the new generation fails to start, the old one stays current, and the failure is printed and retried at the next
check.

Runs already going finish on their own generation, however long they wait.

A project's `.fact/` change needs no generation: the running worker loads the new config version beside the old one.

`fact versions` shows the generations, their runs and whether an upgrade is due.

A rollback is `fact use <older ref>`, another upgrade.

### Shutting down

`fact shutdown`, or Ctrl-C on `fact dev`, stops the processes, not the runs: every worker gracefully, then the API, then
Temporal.

A running agent step ends as interrupted, so the next start resumes its session. Other activities retry once their
heartbeat times out.

Runs stay open in Temporal and carry on at the next `fact dev`. Only the agent turn and the check in progress are
redone. There is no flag to wait on and nothing to cancel.

## A breaking upgrade

### Migrations are additive

Two generations share one database, so a migration keeps the previous generation working. It adds tables, nullable
columns and columns with a server default.

A migration that drops, renames or alters a column or table, adds a constraint to an existing table, or adds a required
column with no server default is breaking, and declares it. A test fails on one that does not.

An upgrade is also breaking when the running pin's migration is not an ancestor of the new one.

Stored data is still never fixed up before 1.0, and a database reset stays allowed, as a breaking upgrade. Additive
migrations narrow "no backwards compatibility before 1.0" only between neighbouring generations.

Breaking migrations should be rare, since the factory mostly adds.

### An API that refuses older generations is breaking too

While a generation drains, its workers call the newest API to record their runs' outputs, ends and statuses. If that API
refused them, their runs could not record their end and would hold their slots.

A change that would cause this raises `API_COMPAT`: a route an older worker calls removed or renamed, a payload it sends
rejected, a credential it does not send required. An upgrade across a different value is breaking.

Additions an older worker never calls, and changes that only the UI or a runner of the same generation sees, leave it
alone.

### A breaking upgrade stops and restarts the open runs

No person is involved.

1. The scheduler stops, and the open runs and their tasks are recorded on disk, so a crash part way resumes the upgrade.
2. Each open run is stopped gracefully on its own generation. It writes its handoff note and keeps its branch and PR.
3. The upgrade runs as usual, with its migrations, and the old generations stop.
4. Each recorded task starts again as a restart, which releases the hold the stop added, and resumes from its branch
   with the handoff note. A pool's pause and the project's budget hold it as they hold any run. The scheduler turns back
   on if it was on.

### On the hosted factory

The deploy prepares a breaking upgrade before the new version is in place, since the old workers can no longer call the
new API.

1. The deploy finds that the upgrade is breaking, by the two rules above, comparing the commit production runs with the
   one it deploys. It asks the API to prepare.
2. The API records the upgrade and nothing new starts, as under a [halt](operations.md#halt). Every open run is
   recorded, then stopped gracefully on its own version. One not stopped within `upgrade.stop_limit` is terminated, also
   when its runner does not answer.
3. Once no run is open, the deploy goes on: the `.railway/` change if there is one, then the code. The upgrade is
   prepared once for both.
4. New work starts again. Each recorded task starts again once a runner of its project serves the new version, as after
   the drain limit.

**A deploy that fails gives the factory back.** It withdraws the upgrade, and the recorded tasks start again on the
version still running. An upgrade neither carried out nor withdrawn within an hour withdraws itself, so a deploy that
died never leaves the factory held.

A person's halt is separate and stays: an upgrade never releases it.

While an upgrade holds the factory, every page says that fact is upgrading and that work resumes by itself.

When the API is down, nothing can be prepared and the deploy goes on: it is how the factory comes back.

The deploy proves who it is with the token GitHub gives its job, accepted only for fact's own repository, `main` and the
deploy environment: [access](access.md). Why: there is no secret to store, renew or leak.

## fact builds itself on production

From 1.0 fact's own project lives on the production factory, on a runner pool of its own. A local factory works on
fact's tasks only when an issue is routed to it: [hosting](hosting.md).

A change to fact merges to `main` and reaches production only with a release, so the factory running a run is never the
code that run changes.

fact's `.fact/` is the exception: production reads it from `main` at once, before the release whose SDK it may need. One
rule covers every project, fact included.

**A project runs on its newest compatible config.** A `.fact/` change that needs a newer fact raises the `fact` range in
`.fact/project.yaml` in the same change.

A factory whose version that range excludes keeps the project on the newest commit of its default branch whose range
includes it. That commit is recorded per project, so a restart and a new worker find it.

The scheduler keeps starting the project's tasks there. A notice, not an error, says which version the project waits
for, until a release satisfies the range.

Otherwise a `.fact/` change landing before its release would leave the project with no version at all, and stop fact's
own work.

fact's CI also checks its `.fact/` against the production release's SDK. It must pass there, or its range must exclude
that release, so a range left unraised fails CI rather than production.

In the other direction, from 1.0 a `1.x` factory runs every project config whose range a `1.x` satisfies.

A break-glass path needs no fact: release the previous version, restore from backup, or work by hand with Claude Code.
It is a runbook tried once on staging.

## Committed surfaces and deprecation

From 1.0, what a project or another machine relies on is committed, and removed only after a deprecation window:
[workflow versions](workflow-versions.md). The committed routes are those of the `runner`, `pool` and `public` classes
and the GitHub job's exchange. The `user` and `service` routes change when a task asks, with `API_COMPAT` covering older
workers.

Before 1.0 a breaking change moves the minor version, and nothing is kept for compatibility.
