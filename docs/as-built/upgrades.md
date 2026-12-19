# Upgrades

How a new version of fact takes over while runs go on: worker generations, following a branch on your machine, following the API in the cloud, and the upgrades that stop runs. A change to a project's `.fact/` needs none of this ([workflow versions](workflow-versions.md)).

An upgrade never waits for runs to end: several go at once and some wait on people for days, so a moment with none active never comes. A run finishes on the version it started on, unless that version drains too long in the cloud or the upgrade is breaking.

## Worker generations

A worker generation is one factory pin with each project's home SHA and config version, recorded in `<data_dir>/run/generations/<n>-<factory SHA, 12 characters>.json` (`core/src/fact/core/generations.py`).

Each generation has its own control worker and runner, `worker-<id>-control` and `worker-<id>-runner`, both started from that generation's pin. There is one API, always the newest pin's, and workers of older pins call it.

The newest generation is the one with the greatest number. Only it records projects it does not hold yet and makes its versions current, so new runs start on it.

Why a number: a home SHA is known only once the worker has started, and "newest" must not depend on clocks.

Both processes record what they serve in the one record: the control worker the factory project's home SHA, the runner its projects', their swaps and the projects it refused. The worker records the home SHAs because only it has loaded them; every later start then loads the same ones.

A worker refuses to start from another factory checkout than its generation's. An older generation started again, after a reboot for example, serves the runs pinned to it and takes no new ones.

Two generations' workers poll the same `control` and runner queues under different build ids, and Temporal sends each run's activities to its own build.

`fact dev` from the source tree runs one unrecorded set of workers at the projects' heads. Runs pinned to an older version wait there.

### Starting a generation

A new record comes with `<id>.starting`. The control worker removes it once its version is current, and only then does the generation's runner load anything.

A newest generation whose worker exits before that has failed to start. It is deleted, so the one before stays current, and the next check tries again. Its runner exits too.

### When a generation stops

The newest generation always runs. An older one runs while one of its versions, its replaced config versions included, is current, ramping or draining in Temporal, or has an open workflow of any sort pinned to it (a run, a chat, a hook). Every supervisor asks every 15 s, by the rules of `fact.core.version_drainage`. Each version is asked within its own 10 s, eight at a time, so many generations make the check longer, never "cannot tell".

`fact dev` and `fact control` ask Temporal themselves. A runner whose Temporal connection uses a JWT (`temporal.jwt`) asks the API, `POST /api/v1/runner/versions-in-use` ([Runner credentials](runner-access.md), What a pool token reaches), which asks Temporal for it. A version of a project its pools no longer serve, or of a deleted one, is never named, so it keeps no generation: the runner can no longer serve it.

Why the API asks: a runner's JWT may not describe the factory project's versions, which every generation records, nor count workflows, and it reaches no namespace of a project the runner no longer serves. Its rights stay as they are, and one refusal no longer keeps every generation running.

Once all its versions are drained, its workers are stopped gracefully. Temporal checks drainage every few minutes, so this comes a few minutes after the last run ends.

An older generation whose build ids are all the newest's is superseded, which happens when a home's only change was outside `.fact/`. It stops once the newest has started.

Why: the newest's workers poll the same versions, so the older one's would never drain. `fact cleanup` then removes its record and not the versions, which would go from under the newest's runs.

Under `fact runner` and `fact control`, the supervisor then deletes the drained generation's record once its workers have exited, and removes what only it used: its venv or factory pin, its project checkouts, its logs, its sandbox images and tools volumes, and what uv's cache holds for its commit. Under `fact dev`, `fact cleanup` does that ([the factory CLI](factory-cli.md), What a runner removes by itself).

While the question cannot be answered (Temporal or, for a runner, the API down or refusing), no older generation is started or stopped. The supervisor logs why once, again only when the reason changes, and once it is answered again. After a shutdown or a reboot, every generation that still has runs starts again.

### A run no worker serves

A stop is handled by the run's own generation. A run whose version no worker serves, its pin deleted for example, never processes one.

"Terminate at once" on its page ends it: the API terminates the workflow and records the run `stopped`, holding its task as any stopped run does. No handoff note is written and the workspace stays on disk ([run lifecycle](run-lifecycle.md)).

## A new pin on your machine

`fact dev --pinned` looks at `pinned/current` every 15 s. When `fact use` has moved it, a new generation is recorded, the API restarts from the new pin, and the new workers start beside the old ones.

A rollback is `fact use` of an older commit.

### Following a branch

`fact dev --follow <ref>` does it by itself: every 60 s it fetches the ref, and when it moved past the newest generation's pin, it pins it and starts the generation.

With `--on version`, only a change of the fact version in the root `pyproject.toml` counts, read with `git show`. The default is every commit. It starts on the current pin, and pins the ref first when nothing is pinned.

A home that moves starts nothing, as the running worker loads the new config version itself.

Neither the scheduler nor any run is touched, unless the upgrade is breaking. Nothing is added while the newest generation is still starting. A failed check or pin is printed and tried again at the next one.

### The CLI follows the pin

The `fact dev` a person starts with `--pinned` or `--follow` is a launcher. It runs `fact dev --in-pin` from the current pin's environment, and that one supervises.

When a new pin changes `cli/` or `core/`, the supervising process exits with code 75 and leaves every process running. The launcher starts it again from the new pin, and it adopts them.

Why a launcher that waits on a child and not an `exec`: on Windows `os.execv` starts a new process and hands the console back to the shell.

Killing the launcher makes the process it runs exit too, so no supervisor is left holding the lock. The factory's processes keep running for the next `fact dev`.

## Breaking upgrades

An upgrade is breaking when the old and the new version cannot share one database or one API:

- A migration between the two pins says `breaking = True`, or the old head is not an ancestor of the new one.
- `API_COMPAT` (`core/src/fact/core/api_compat.py`) differs between the pins. A pin without the file counts as 1.

Both are read as source from each pin, never imported, so the CLI can check a version it does not run.

Why `API_COMPAT`: a generation once drained its runs against an API that answered 401 to each of its calls, so they stayed `running` and held their slots for hours. Nothing checks that a change which refuses old workers raises it; its author must.

The new pin is prepared but not made current. The upgrade then goes through three phases, each written to `<data_dir>/run/upgrade.json`, so a `fact dev` that starts with that file finishes it:

1. **Stopping.** The scheduler is turned off, and each open run is stopped with the reason `breaking upgrade`. Once all have ended, the open runs are listed again, as a start under way may have added one.
2. **Upgrading.** The pin is made current and its generation started, and the API migrates. Once its worker is through its start, the older generations are stopped and forgotten.
3. **Restarting.** Each stopped run's task is started again as a manual start that overrides its dependencies, as it was already running, and the scheduler goes back to its previous state.

A run that ended another way meanwhile (merged, closed, needing a person) is not started again. A start the API refuses is logged and skipped.

A run that will not stop keeps the upgrade waiting, since forcing it is a person's decision. An API out of reach is asked again at the next check, every 5 s. No follow check runs meanwhile.

A pin that `fact use` makes current during the upgrade replaces the upgrade's own.

## The cloud upgrade

A hosted API changes version when it is deployed. `fact runner` and `fact control` each follow it: every `upgrade.poll_seconds` (60 s) they read `GET /api/v1/version`, and when its factory SHA is not their newest generation's, they prepare that version and start its generation beside the running ones.

At its start, on an empty disk too, the supervisor first serves each older version the API lists with open runs, loading exactly the project versions those runs are pinned to, and then the API's version as the newest.

Why the API keeps that list: the control worker's disk is empty after each restart.

An older version it cannot prepare is logged and tried again while it has open runs, so the API's version always starts. Once the older one is served, the API's version starts again as the newest.

The supervisor of a checkout or of an image is not upgraded by this; only the workers it runs are. An installed runner's is ([the factory CLI](factory-cli.md), An installed runner).

Each supervisor removes what its drained versions leave, and a runner the workspaces of runs that ended over 7 days ago, in a thread that never holds an upgrade ([the factory CLI](factory-cli.md), What a runner removes by itself).

### Restarting the runs left behind

`fact control` also stops runs on older versions and starts their tasks again on the current one, once the API's version is started. `fact dev --follow` never does this. It looks every `upgrade.poll_seconds`.

- A run in a long wait is stopped at the next check. It holds no slot and asks for none, so a run computing, waiting for CI or asking for a slot again finishes where it is.
- A run still open `upgrade.drain_limit` (2 h) after its version stopped being current is stopped too. Each version counts its own limit, however many land after it.

The stop is graceful, with the reason `upgrade`. A run not stopped after `upgrade.stop_limit` (10 min) is terminated.

Once the run shows `stopped`, its task starts again as a manual start, from the pushed branch and the PR. The new run gets the handoff note, except after a termination, which leaves none. A start the API refuses is recorded as a note and not repeated.

Each run is recorded through the API before it is asked to stop (`upgrade_restarts`). A control worker restarted part way then finds it, terminates it on time and starts its task.

Every time compared is the API's, so no clock skew between services matters. The scheduler is never touched, and an error on one run does not hold the others.

## Reading the versions

### `GET /version`

`GET /api/v1/version` is public and read-only. It gives the API's fact version and factory SHA, where the UI and runners report errors, and the public address of Temporal.

Its `open` lists every factory version with open runs, oldest first, with the project versions they are pinned to and when it stopped being current. A version this API never ran is named by the 12 characters of its build ids.

The API records its SHA at each start, in the table `factory_versions`, and marks the one current until then as superseded. Two instances starting on the same SHA both succeed.

### `GET /versions`

`GET /api/v1/versions` describes the generations on this machine: their workers, each project version's state in Temporal, its open runs, and the pins no generation uses. While Temporal cannot be asked, every state is null and `temporal_error` says why.

Why the API reads the files itself: it shares the data folder with `fact dev`, and an unreachable Temporal should not hide what is on disk.

`fact versions` prints it, and says that an upgrade is due when `origin/main` in the source tree is not the current pin. It does not fetch. With the API down it prints the pins on disk alone.
