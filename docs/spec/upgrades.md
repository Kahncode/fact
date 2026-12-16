# Upgrades

How the hosted factory and a local one move to a new version while runs go on, what makes an upgrade breaking, and what fact promises not to change. How a run is pinned to its version is in [workflow versions](workflow-versions.md).

Several runs go at once and some wait on people for days, so there is never a moment with no run active. An upgrade never waits for every run to end, and stopping or starting the factory never loses a run.

Every process can be thrown away at any time. What a run needs lives in Temporal, the database, the artifact store and, while it computes, the workspace on disk.

## Upgrades

The hosted factory upgrades itself, with nobody at a runner's machine, and never stops all execution. A local factory follows its own rules, below.

1. **A version bump deploys.** CI is the only deploy trigger: Railway's own auto-deploy is off on every service.

   A push to `main` that changes the version in the root `pyproject.toml`, a patch included, deploys once CI is green. A commit that keeps the version deploys nothing, so planning's pushes to the spec deploy nothing. A red CI deploys nothing.

   CI deploys the API and the task sync, which runs the migrations first. `control-worker` and `temporal` deploy only when their image changed.

   A `.fact/` change needs no deploy: it is a config version.

   From 1.0 a version bump deploys to staging, and production deploys only a release a person cuts: [hosting](hosting.md).

2. **Workers follow the API.** The control worker and every runner read the API's version every minute. When it moves, each starts the new version next to the one it runs, so no worker runs ahead of the database. A runner's machine only has to be on.

3. **Only workers run two versions.** The API, the UI, the database, Temporal and the task sync always run the newest version, and the API stays compatible with the old workers. New runs start on the new version.

   The old version lives on only in the control worker, for the factory's own workflows, and on the runners, for their projects'.

4. **Active runs finish on their version; waiting runs restart.** A run is pinned to the version that started it and never moves to another. Why: [Runs never move to another version](../adr/2026-11-29-runs-never-move-to-another-version.md).

   A run that holds a slot, computing or waiting for CI, finishes on the old version.

   A run waiting on a person is stopped at once, reason `upgrade`, with its handoff note, keeping its branch and PR. Its task starts again on the new version as a manual start, which asks for the review again or asks its question again if it needs to.

   Every version bump does this, a patch included. Restarting a waiting run costs little, since it holds no workspace.

5. **An old version goes once drained, within a limit.** When its last active run ends, its workers stop and it is deleted.

   `upgrade.drain_limit` (2 hours) counts from when the version stopped being current. A run still open on it then is stopped gracefully with its handoff note, and its task starts again on the current version.

   `upgrade.stop_limit` (10 minutes) bounds that stop. A run that has not shown `stopped` by then is terminated. Its task starts again from its pushed branch and PR with no handoff note, since every step that writes has already pushed its commits. A workspace it left is removed by the cleanup.

   Draining is bounded by time, not by a number of versions. However many versions land meanwhile, each active run keeps its full drain limit. A cap on the number would stop active runs whenever versions land quickly.

   No age limit keeps waiting runs on old versions, which would pile versions up. Both choices are revisited at 1.0, when a cap of two versions may fit the cloud.

6. **The control worker is not redeployed on a version bump.** Its image is a supervisor that follows the API like a runner.

   After a crash, or a redeploy of its own image, its disk is empty. It fetches and serves the current version and every older one that still has open runs, which then drain as in 4 and 5. Their drain limit still counts from when each stopped being current, which is recorded with the version and not in the process.

   Stopping a run gracefully needs that run's own workflow code, so a version is never dropped while it has open runs.

   The control worker's versions hold only the factory project's runs. A project's runs are on its runners' versions, which do the same at their start.

7. **A breaking upgrade stops and restarts every open run**, below, automatically in the cloud too. From 1.0 migrations expand, then contract, and nothing stops every run.

## Upgrading while it runs

These rules are the local factory's, under `fact dev`.

### What runs

The factory's own repository is its first project, so the running factory must never be the code an agent is editing. It runs from a pinned checkout (`fact use <ref>`, `fact dev --pinned`), and agents work only in clones of their own.

A change to fact follows the same classification as a change to any project. CI is the gate: a version whose CI passed is trusted to start, with no health check of its own.

Temporal starts first and stops last.

There is one API, always from the newest pin. Old workers call it, and every client call to it retries while it restarts. The scheduler's on or off state is in the database, so a restart keeps it.

There is one control worker and one runner per worker generation: a factory pin with each project's home commit at the time it started.

The newest generation is current. An older one runs while Temporal reports runs still pinned to any of its versions, then stops.

After a reboot every generation with open runs starts again, so a run never stalls on a version no worker serves.

### Processes outlive `fact dev`

`fact dev` is a small loop that makes what runs match what should run.

Each process it starts is detached and has a record on disk, with its start time, so a reused process id is never taken for it.

A restarted `fact dev` adopts the live processes it finds and starts the missing ones, so restarting it touches no running work.

A lock refuses a second `fact dev` on the same data directory.

Each process watches a stop file, so it can be asked to stop gracefully on every platform. Windows has no such signal for a detached process.

### An upgrade adds a generation

An upgrade never replaces a generation. It happens when the followed ref moves (`fact dev --follow`, checked every 60 seconds) or after a `fact use` by hand. A new version runs only once a person pinned it or started the follow.

1. The new version is pinned and its environment built. Nothing running is touched.
2. The API restarts from the new pin and runs the database migrations.
3. The new generation's workers start next to the old ones and make its versions current, so new runs start on it.

If the new generation fails to start, the old one stays current, and the failure is printed and retried at the next check.

Runs already going finish on their own generation, however long they wait.

A project's `.fact/` change needs no generation: the running worker loads the new config version beside the old one.

`fact versions` shows the generations, their runs and whether an upgrade is due.

A rollback is `fact use <older ref>`, another upgrade.

### Shutting down

`fact shutdown`, or Ctrl-C on `fact dev`, stops the processes, not the runs: every worker gracefully, then the API, then Temporal.

A running agent step ends as interrupted, so the next start resumes its session. Other activities retry once their heartbeat times out.

Runs stay open in Temporal and carry on at the next `fact dev`. Only the agent turn and the check in progress are redone. There is no flag to wait on and nothing to cancel.

## A breaking upgrade

### Migrations are additive

Two generations share one database, so a migration keeps the previous generation working. It adds tables, nullable columns and columns with a server default.

A migration that drops, renames or alters a column or table, adds a constraint to an existing table, or adds a required column with no server default is breaking, and declares it. A test fails on one that does not.

An upgrade is also breaking when the running pin's migration is not an ancestor of the new one.

Stored data is still never fixed up before 1.0, and a database reset stays allowed, as a breaking upgrade. Additive migrations narrow "no backwards compatibility before 1.0" only between neighbouring generations.

Breaking migrations should be rare, since the factory mostly adds.

### An API that refuses older generations is breaking too

While a generation drains, its workers call the newest API to record their runs' outputs, ends and statuses. If that API refused them, their runs could not record their end and would hold their slots.

A change that would cause this raises `API_COMPAT`: a route an older worker calls removed or renamed, a payload it sends rejected, a credential it does not send required. An upgrade across a different value is breaking.

Additions an older worker never calls, and changes that only the UI or a runner of the same generation sees, leave it alone.

### A breaking upgrade stops and restarts the open runs

No person is involved.

1. The scheduler stops, and the open runs and their tasks are recorded on disk, so a crash part way resumes the upgrade.
2. Each open run is stopped gracefully on its own generation. It writes its handoff note and keeps its branch and PR.
3. The upgrade runs as usual, with its migrations, and the old generations stop.
4. Each recorded task starts again as a manual start, which releases the hold the stop added, and resumes from its branch with the handoff note. The scheduler turns back on if it was on.

## fact builds itself on production

From 1.0 fact's own project lives on the production factory, on a runner pool of its own. A local factory works on fact's tasks only when an issue is routed to it: [hosting](hosting.md).

A change to fact merges to `main` and reaches production only with a release, so the factory running a run is never the code that run changes.

fact's `.fact/` is the exception: production reads it from `main` at once, before the release whose SDK it may need. One rule covers every project, fact included.

**A project runs on its newest compatible config.** A `.fact/` change that needs a newer fact raises the `fact` range in `.fact/project.yaml` in the same change.

A factory whose version that range excludes keeps the project on the newest commit of its default branch whose range includes it. That commit is recorded per project, so a restart and a new worker find it.

The scheduler keeps starting the project's tasks there. A notice, not an error, says which version the project waits for, until a release satisfies the range.

Otherwise a `.fact/` change landing before its release would leave the project with no version at all, and stop fact's own work.

fact's CI also checks its `.fact/` against the production release's SDK. It must pass there, or its range must exclude that release, so a range left unraised fails CI rather than production.

In the other direction, from 1.0 a `1.x` factory runs every project config whose range a `1.x` satisfies.

A break-glass path needs no fact: release the previous version, restore from backup, or work by hand with Claude Code. It is a runbook tried once on staging.

## Committed surfaces and deprecation

From 1.0, what a project or another machine relies on is committed, and removed only after a deprecation window: [workflow versions](workflow-versions.md). The committed routes are those of the `runner`, `pool` and `public` classes and the GitHub job's exchange. The `user` and `service` routes change when a task asks, with `API_COMPAT` covering older workers.

Before 1.0 a breaking change moves the minor version, and nothing is kept for compatibility.
