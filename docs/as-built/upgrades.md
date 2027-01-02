# Upgrades

How a new version of fact takes over while runs go on: worker generations, following a branch on your machine, following
the API in the cloud, and the upgrades that stop runs, on your machine and on the hosted factory. A change to a
project's `.fact/` needs none of this ([workflow versions](workflow-versions.md)).

An upgrade never waits for runs to end: several go at once and some wait on people for days, so a moment with none
active never comes. A run finishes on the version it started on, unless that version drains too long in the cloud or the
upgrade is breaking.

## Worker generations

A worker generation is one factory pin with each project's home SHA and config version, recorded in
`<data_dir>/run/generations/<n>-<factory SHA, 12 characters>.json` (`core/src/fact/core/generations.py`).

Each generation has its own runner, `worker-<id>-runner`, started from that generation's pin. There is one API, always
the newest pin's, and runners of older pins call it.

The newest generation is the one with the greatest number. Only it records projects it does not hold yet and makes its
versions current, so new runs start on it.

Why a number: a home SHA is known only once the worker has started, and "newest" must not depend on clocks.

The runner records what it serves: its projects' home SHAs, their swaps, the projects it refused and those it serves
fact's [built-in workflows](builtin-workflows.md#serving) for. It records the home SHAs because only it has loaded them;
every later start then loads the same ones.

A worker refuses to start from another factory checkout than its generation's. An older generation started again, after
a reboot for example, serves the runs pinned to it and takes no new ones.

Two generations' workers poll the same `control` and runner queues under different build ids, and Temporal sends each
run's activities to its own build.

Only one generation's runner advertises the machine's capacity to the API: the newest whose heartbeat is fresh on disk,
counting the slots and runs the older ones still hold ([runner pools](runner-pools.md#capacity)).

`fact dev` from the source tree runs one unrecorded set of workers at the projects' heads. Runs pinned to an older
version wait there.

### Starting a generation

A new record comes with `<id>.starting`. The runner removes it once its versions are current, or at once when it starts
with no pool and waits for one. Under `fact dev` with no pool to serve ([the factory CLI](factory-cli.md), Its runner's
pools), the supervisor removes it, so a factory without a runner still upgrades.

A newest generation whose worker exits before that has failed to start. It is deleted, so the one before stays current,
and the next check tries again.

### When a generation stops

The newest generation always runs. An older one runs while one of its versions, its replaced config versions and the
built-in workflows' included, is current, ramping or draining in Temporal, or has an open workflow of any sort pinned to
it (a run, a chat, a hook). Every supervisor asks every 15 s, by the rules of `fact.core.version_drainage`. Each version
is asked within its own 10 s, eight at a time, so many generations make the check longer, never "cannot tell".

`fact dev` asks Temporal itself. A runner whose Temporal connection uses a JWT (`temporal.jwt`) asks the API, `POST
/api/v1/runner/versions-in-use` ([Runner credentials](runner-access.md), What a pool token reaches), which asks Temporal
for it. A version of a project its pools no longer serve, or of a deleted one, is never named, so it keeps no
generation: the runner can no longer serve it. A runner left with no pool does not ask, and keeps no older generation.

Why the API asks: a runner's JWT may not count workflows, and it reaches no namespace of a project the runner no longer
serves. Its rights stay as they are, and one refusal no longer keeps every generation running.

Once all its versions are drained, its workers are stopped gracefully. Temporal checks drainage every few minutes, so
this comes a few minutes after the last run ends.

An older generation whose build ids are all the newest's is superseded, which happens when a home's only change was
outside `.fact/`. It stops once the newest has started.

Why: the newest's workers poll the same versions, so the older one's would never drain. `fact cleanup` then removes its
record and not the versions, which would go from under the newest's runs.

Under `fact runner`, the supervisor then deletes the drained generation's record once its workers have exited, and
removes what only it used: its venv or factory pin, its project checkouts, its logs, its sandbox images and tools
volumes, and what uv's cache holds for its commit. Under `fact dev`, `fact cleanup` does that ([the factory
CLI](factory-cli.md), What a runner removes by itself).

While the question cannot be answered (Temporal or, for a runner, the API down or refusing), no older generation is
started or stopped. The supervisor logs why once, again only when the reason changes, and once it is answered again.
After a shutdown or a reboot, every generation that still has runs starts again.

### A run no worker serves

A stop is handled by the run's own generation. A run whose version no worker serves, its pin deleted for example, never
processes one.

"Terminate at once" on its page ends it: the API terminates the workflow and records the run `stopped`, holding its task
as any stopped run does. No handoff note is written and the workspace stays on disk ([run lifecycle](run-lifecycle.md)).

## A new pin on your machine

`fact dev --pinned` looks at `pinned/current` every 15 s. When `fact use` has moved it, a new generation is recorded,
the API restarts from the new pin, and the new workers start beside the old ones.

A rollback is `fact use` of an older commit.

### Following a branch

`fact dev --follow <ref>` does it by itself: every 60 s it fetches the ref, and when it moved past the newest
generation's pin, it pins it and starts the generation.

With `--on version`, only a change of the fact version in the root `pyproject.toml` counts, read with `git show`. The
default is every commit. It starts on the current pin, and pins the ref first when nothing is pinned.

A home that moves starts nothing, as the running worker loads the new config version itself.

Neither the scheduler nor any run is touched, unless the upgrade is breaking. Nothing is added while the newest
generation is still starting. A failed check or pin is printed and tried again at the next one.

### The CLI follows the pin

The `fact dev` a person starts with `--pinned` or `--follow` is a launcher. It runs `fact dev --in-pin` from the current
pin's environment, and that one supervises.

When a new pin changes `cli/` or `core/`, the supervising process exits with code 75 and leaves every process running.
The launcher starts it again from the new pin, and it adopts them.

Why a launcher that waits on a child and not an `exec`: on Windows `os.execv` starts a new process and hands the console
back to the shell.

Killing the launcher makes the process it runs exit too, so no supervisor is left holding the lock. The factory's
processes keep running for the next `fact dev`.

## Breaking upgrades

An upgrade is breaking when the old and the new version cannot share one database or one API:

- A migration between the two pins says `breaking = True`, or the old head is not an ancestor of the new one.
- `API_COMPAT` (`core/src/fact/core/api_compat.py`) differs between the pins. A pin without the file counts as 1.

Both are read as source from each pin, never imported, so the CLI can check a version it does not run.

Why `API_COMPAT`: a generation once drained its runs against an API that answered 401 to each of its calls, so they
stayed `running` and held their slots for hours. Nothing checks that a change which refuses old workers raises it; its
author must.

The new pin is prepared but not made current. The upgrade then goes through three phases, each written to
`<data_dir>/run/upgrade.json`, so a `fact dev` that starts with that file finishes it:

1. **Stopping.** The scheduler is turned off, and each open run, a paused one included, is stopped with the reason
   `breaking upgrade`. Once all have ended, the open runs are listed again, as a start under way may have added one.
2. **Upgrading.** The pin is made current and its generation started, and the API migrates. Once its worker is through
   its start, the older generations are stopped and forgotten.
3. **Restarting.** Each stopped run's task, a paused one's too, is started again as a [restart](scheduler.md#slots) that
   overrides its dependencies, as it was already running, and the scheduler goes back to its previous state.

A run that ended another way meanwhile (merged, closed, needing a person) is not started again. A start the API refuses
is logged and skipped. It refuses to start a dry run again (a benchmark's, a scoring run), here as on the hosted
factory: a restart is a live run.

A run that will not stop keeps the upgrade waiting, since forcing it is a person's decision. An API out of reach is
asked again at the next check, every 5 s. No follow check runs meanwhile.

A pin that `fact use` makes current during the upgrade replaces the upgrade's own.

## The cloud upgrade

A hosted API changes version when it is deployed. `fact runner` follows it: every `upgrade.poll_seconds` (60 s) it reads
`GET /api/v1/version`, and when its factory SHA is not its newest generation's, it prepares that version and starts its
generation beside the running ones.

At its start, on an empty disk too, the supervisor first serves each older version the API lists with open runs, loading
exactly the project versions those runs are pinned to, and then the API's version as the newest.

Why the API keeps that list: a machine that just joined, or lost its disk, has no record of them.

An older version it cannot prepare is logged and tried again while it has open runs, so the API's version always starts.
Once the older one is served, the API's version starts again as the newest.

The supervisor of a checkout is not upgraded by this; only the workers it runs are. An installed runner's is ([the
factory CLI](factory-cli.md), An installed runner).

The supervisor removes what its drained versions leave and the workspaces of runs that ended over 7 days ago, in a
thread that never holds an upgrade ([the factory CLI](factory-cli.md), What a runner removes by itself).

### Restarting the runs left behind

A project's own runner has its runs on older versions stopped and their tasks started again on the current one. Once its
newest worker serves the API's version, `fact runner`'s supervisor says so every `upgrade.poll_seconds`, with its pool
tokens (`cli/src/fact/cli/upgrade_served.py`, `POST /api/v1/runner/upgrade/served`). The API then moves on the runs of
those pools' projects alone (`fact.api.upgrade_restarts`), after its response. `fact dev` never does this.

A runner starts a version even when a project refuses it (its `.fact/` fails the check, or its image does not build),
and the old version then stays current for that project. So the API asks Temporal for the current version in the
project's namespace before it stops a run or starts its task again. It asks for the deployment the run is on,
`wf-<project>` or `builtin-<project>`, and only when the project has something to move on. A refused project's own runs
go on where they are until a version of it loads. Its built-in workflows' runs still move on, held after a breaking
upgrade as every start of the project is.

A run on an older version goes on there, computing, waiting for CI or waiting on a person (a review, a gate, a
question): a deploy alone stops none. One still open `upgrade.drain_limit` (24 h) after its version stopped being
current is stopped. Each version counts its own limit, however many land after it. Why a day for every run: [A version
drains for a day](../adr/2026-12-19-a-version-drains-for-a-day.md).

The stop is graceful, with the reason `upgrade`. A run not stopped after `upgrade.stop_limit` (10 min) is terminated in
Temporal by the API, which needs no worker.

Once the run shows `stopped`, its task starts again as a [restart](scheduler.md#slots), held by a pool's pause and the
project's budget, from the pushed branch and the PR. The new run gets the handoff note, except after a termination,
which leaves none. A start the API refuses is recorded as a note and not repeated.

Several runners of a project all say it, and each restart still happens once. The run's row in `upgrade_restarts` is
inserted once, before the run is asked to stop, and the call that inserted it stops the run. A terminate or a start is
done by the call that claimed the row (`claimed_at`, one atomic update). A claim older than 10 minutes is of a call that
died and is taken over, and a task it had already started is not started twice.

Why the API does it and not the runner: the claim must be shared by every runner of the project, and the API already
owns starts and stops. The runner's word is needed because only it knows it is through its start.

Every time compared is the API's, so no clock skew between machines matters. The scheduler is never touched, and an
error on one run does not hold the others.

### A breaking hosted deploy

A hosted deploy puts the new API in place while the old workers still call it, so a breaking one stops every run first.
`scripts/breaking_deploy.py` (`held`) is the one step CI's `deploy` job (`railway_deploy.py`) and the `Deploy` workflow
(`manual_deploy.py`) take, through `railway_deploy.put_in_place`, around the apply of `.railway/` and the deploy of the
code. The apply is planned and checked before it (`scripts/railway_apply.py`, [Changing the
project](../guides/deploy-railway.md#changing-the-project)), so a configuration that cannot go out stops no run. Then:

1. It reads both rules of [Breaking upgrades](#breaking-upgrades) from git, between the commit the API runs and the one
   deployed, with `fact.core.migration_rules.breaking_between` on the files it needs of each commit. A commit git cannot
   read counts as breaking. Any other deploy stops nothing.
2. It asks the API to prepare the upgrade (`POST /api/v1/upgrade/breaking`, `fact.api.breaking_upgrade`). The API
   records it in `breaking_upgrades` and commits, and from then on `start_task` refuses every start the halt refuses,
   with a reason of its own, and `start_next` starts nothing, with the hold `upgrading` (`fact.api.upgrade_hold`). Then
   each open run is recorded in `upgrade_restarts` with the cause `breaking`, and only then is its workflow cancelled
   with the reason `breaking upgrade`, so the run stops gracefully on its own version.
3. It waits up to 20 minutes, reading `GET /api/v1/upgrade/breaking` every 15 s, until no run is open. Each read moves
   the upgrade on: a run started meanwhile is recorded and stopped, and a run not stopped within `upgrade.stop_limit` is
   terminated in Temporal and recorded `stopped` by the API itself, as Terminate at once does, so no worker is needed.
   Runs still open after the wait withdraw the upgrade and fail the deploy.
4. It applies `.railway/` when the deploy moves forward, then deploys the code. When the apply or the deploy fails and
   the API does not run the commit, it withdraws the upgrade (`DELETE`). A step that fails once the API runs it (the
   Supabase emails) withdraws nothing, as a withdraw would start the tasks again on the old workers.
5. An API that starts on the version an open upgrade puts in place carries it out (`carry_out`). Each project then stays
   held until a runner of its says it serves that version and it is current for the project (`Project.served_at`), for
   an hour at most: until then its workflows would run on workers this API refuses.

Once the upgrade has ended, the task of each recorded run that shows `stopped` starts again as a
[restart](scheduler.md#slots) with `override_deps`, held by a pool's pause and the project's budget, with its handoff
note unless the run was terminated; a run that ended another way is only recorded, with a note. They start when a runner
of the project next says it serves the API's version ([Restarting the runs left
behind](#restarting-the-runs-left-behind)): the new one, or the one still running after a withdraw. The upgrade's end is
committed before any of these starts, so its own hold never refuses them. The pool then fills as after a halt's release.

An upgrade neither carried out nor withdrawn an hour after it was prepared holds nothing more, whoever calls, and is
recorded `expired` at the next call that moves it on. Its tasks then start again on the version still running.

A person's halt is a row of its own, which the upgrade never reads to end nor writes: set before or during the upgrade,
it stays, and the restarts wait for its release.

While an upgrade is open, a runner's call moves on that upgrade alone, never a run past its drain limit: a task started
again would be refused, and recorded as done. Preparing also takes over the runs stopped at the drain limit whose tasks
are not started again yet.

When the API does not answer, or answers 404 from before these routes, nothing is prepared and the deploy goes on. The
deploy proves who it is with its job's GitHub OIDC token ([auth](auth.md#policies)). The session (`GET
/api/v1/auth/session`) carries the open upgrade, and every page shows a banner while it holds the factory.

## Reading the versions

### `GET /version`

`GET /api/v1/version` is public and read-only. It gives the API's fact version and factory SHA, whether it is a local
factory (`local_factory`, from `Settings.is_dev_environment`), which decides the steps Connect a runner shows, where the
UI and runners report errors, and the public address of Temporal.

Its `agents` is what a prompt for a person's coding agent names (`fact.core.agent_docs`, `fact.core.fact_check`):
`docs_url`, the index of the [docs for agents](api.md#the-docs-for-agents) the API serves, on the factory's own address,
and `check_command`, the one line that runs `fact-check .fact` with only `uv` at the API's commit, or at `main` when the
commit is `unknown`.

Its `open` lists every factory version with open runs, oldest first, with the project versions they are pinned to
(`built_in` for fact's built-in workflows served for the project) and when it stopped being current. A version this API
never ran is named by the 12 characters of its build ids.

The API records its SHA at each start, in the table `factory_versions`, and marks the one current until then as
superseded. Two instances starting on the same SHA both succeed.

### `GET /versions`

`GET /api/v1/versions` describes the generations on this machine: their workers, each project version's state in
Temporal, its open runs, and the pins no generation uses. While Temporal cannot be asked, every state is null and
`temporal_error` says why.

Why the API reads the files itself: it shares the data folder with `fact dev`, and an unreachable Temporal should not
hide what is on disk.

`fact versions` prints it, and says that an upgrade is due when `origin/main` in the source tree is not the current pin.
It does not fetch. With the API down it prints the pins on disk alone.
