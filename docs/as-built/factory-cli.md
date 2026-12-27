# The factory CLI

How the `fact` command runs the factory's processes on a machine: `fact dev` and its supervisor, `fact runner` and its user service, and the commands that stop, clean and reset. Upgrading between versions is in [upgrades](upgrades.md), and each command's options are in [the commands guide](../guides/commands.md).

The CLI operates a machine and nothing more. Everything a person does with tasks, runs and projects is in the UI, over the API; a test checks that no other command is registered.

| Command | What it does |
| --- | --- |
| `fact dev` | Runs the whole factory on this machine |
| `fact use <ref>` | Pins the factory version `fact dev --pinned` runs |
| `fact runner` | Runs a runner, following the API's version |
| `fact shutdown` | Stops the factory's processes, not its runs |
| `fact versions` | Shows where an upgrade stands ([upgrades](upgrades.md)) |
| `fact cleanup`, `fact reset` | Removes what is no longer needed, or everything |
| `fact scheduler` | Switches and steps the dev scheduler |

## `fact dev`

`fact dev` starts Temporal's dev server, the API and a runner, and keeps them running. The runner starts once Temporal's port accepts connections.

Temporal's port is the one of `temporal.address`, passed with `--port`; its UI is on 8233. Why: without `--port` the dev server always listens on its default, and a changed address would point the workers at nothing.

Once Temporal is up, `fact dev` sets the `default` namespace's retention to `temporal.retention_days` (30), as the dev server has no flag for it. The API registers each project's namespace with the same one.

The factory's processes start without the Python environment `fact dev` itself was started in: `VIRTUAL_ENV` is removed and its folder leaves the `PATH`.

Why: workspaces inherit the worker's environment, so a bare `python` in one would otherwise run the factory's own. `uv run` in a workspace now picks the workspace's `.venv`.

`fact dev` also supervises the task sync service, `sync`, with a full pass every 2 minutes and a time box of 60 seconds ([task mirror](task-mirror.md)). It starts once the API accepts connections, from the same build as the API (the newest pin's under `--pinned` and `--follow`, started again on the new pin after an upgrade), stops with the rest, and its output goes to `run/sync.log`.

Once the API is up, it prints and opens a one-time link that signs the browser in. Pinned, it also prints one for the API's own address, as a cookie belongs to one host.

What `fact dev` itself says is appended, with the time, to `run/fact-dev.log`.

### What it asks first

Before it starts or pins anything, the `fact dev` a person starts looks for what it needs (`dev_setup.py`). At a terminal it asks about what is missing, and only that; with everything there it asks nothing.

1. **The Temporal CLI**: the one on the `PATH`, else the pinned one in `~/.fact/tools` (`fact.core.temporal_cli`, the one pin `scripts/install_tools.py` and the tests use too). With neither, it offers to install the pinned one there.
2. **pnpm**: its fix, then Check again.
3. **The GitHub App**: its ID and the file of its private key, saved to `.env` once the key loads. A key that does not is refused with the reason. An empty answer leaves the App for later: `<data_dir>/github-app-later` keeps that, so later starts do not ask again and say it in one line each.

`fact dev --configure` asks about the App again, with what is set as the defaults. Without a terminal nothing is asked, and a missing tool stops `fact dev`, naming its fix.

Under `--pinned` and `--follow` the launcher asks, before anything runs from the pin, and the answers reach every pin's `.env`. It puts the Temporal CLI it found on the pin's `PATH`. Why: the pin may name another version, which nobody installed.

### Its runner's pools

`fact dev`'s runner is like any other: it serves the pools `runner.pools` names, each with its pool token, and nothing else (`dev_runner.py`). The factory's own credential is never a runner credential, so nothing makes a token for it: a person presses Connect a runner in the project's Settings and runs the command it gives, [`fact runner join --dev`](#setting-up-fact-devs-runner).

Until a pool and its token are there, no runner starts, and `fact dev` says once what is missing. It reads the settings again at each check, so the runner starts by itself once they are.

The runner reads its pools itself, from the `fact.local.yaml` and `.env` of the checkout it runs from, and again as soon as one changes. `fact dev` gives it none in its environment. Why: a variable wins over the files at every later read, so a second pool would need a restart.

Why `fact dev` still counts its generation as started then: with no runner to wait for, an upgrade would never complete.

### The UI's dev server

The `fact dev` a person starts also runs Vite from its own repository's `web/`, on port 5173, after installing the packages the lockfile names. A taken port skips it with a message.

Why the install at every start: it costs about a second when nothing changed, and a stale `node_modules` would otherwise go unnoticed.

Vite is not one of the supervised processes: it is neither recorded nor adopted, and it ends with the `fact dev` that started it. On Windows a job object closed with the process ensures that.

Why: it is the developer's workbench on their working copy, not part of the factory that a pin runs. A pinned API serves the pin's own built UI.

## The supervisor and its records

Each process runs detached from `fact dev` and has a record, `<data_dir>/run/<name>.json`: its role, its build, its pid, its start time, its port and its command. Its output goes to `run/<name>.log`, which `fact dev` prints with the name in front. A log over 50 MB is set aside as `<name>.log.1`, replacing the one before, when its process next starts.

Why: restarting `fact dev` must not interrupt running work, and parentage does not survive the parent. The start time means that a reused pid is never taken for the process.

At its start `fact dev` adopts each live process whose command matches, stops one whose command differs (another build), removes the records of the others, and starts what is missing. A process that exits is started again after 5 s.

One `fact dev` runs per data folder: it holds an OS file lock, `<data_dir>/fact-dev.lock`, and a second one, pinned or not, exits naming the pid of the first. A runner holds the same lock on its own folder, and the file says which of the two it is: `fact runner` while this machine's runner runs shows its status instead of an error.

To stop a process, the supervisor writes its stop file `run/<name>.stop` ([workers](workers.md), Stop file). After 30 s its process tree is killed. Temporal watches no stop file and is killed at once, last.

Ctrl-C stops every process in that way. Killing `fact dev` otherwise leaves them running for the next one to adopt.

### Stopping the factory

`fact shutdown` stops the processes from their records, with or without a `fact dev`: the runners first, then the API, then Temporal.

It reads only `data_dir` from the settings (`fact.core.settings_data_dir`), so settings this version refuses never keep a factory running.

It waits for no run. A running agent step ends `AGENT_INTERRUPTED`, the runs stay open in Temporal, and they carry on at the next `fact dev`.

Why: a run may wait on a person for days, so waiting for a moment with no run would never end.

A running `fact dev` notices a stop file it did not write, or a child that exited with its record gone, stops everything and exits 0. The scheduler's switch is left as it is.

## Pinning the factory

`fact use <ref>` fetches, resolves `origin/<ref>` before `<ref>` (`HEAD` is always the local one), and checks the commit out as a detached worktree of the source repository at `<data_dir>/pinned/factory/<sha>`.

It then fetches LFS files, copies the source tree's `.env` and `fact.local.yaml`, runs `uv sync --locked`, builds the UI and writes the SHA to `pinned/current`. Without git LFS or pnpm it fails before fetching anything.

Why a worktree of the source repository: it has the developer's refs, so any branch, tag or SHA can be pinned.

`fact dev --pinned` runs the API and the runner from that checkout's own `.venv`. Agents that work on fact therefore never edit the running factory ([runners](runners.md), The local runner).

A pinned factory reads its own committed `fact.yaml` and its copies of `.env` and `fact.local.yaml`. What `fact dev --configure` and `fact runner join --dev` write is copied to every pin at once (`use.copy_to_pins`), so the versions running take it too; a hand edit reaches the next pin. Why: settings must match the code that reads them. A factory pointed at the source tree's older `fact.yaml` once refused to start. Secrets are copied, not pointed at; a relative key path therefore resolves inside the pin, and `fact dev` saves an absolute one.

## `fact runner`

`fact runner` runs the runner role in the foreground, as a supervisor that follows the API's version ([upgrades](upgrades.md)). `fact dev` starts its own, so in development nobody types it.

`fact runner --no-follow` runs this checkout's runner as one process. `fact runner --github-run` is a [GitHub runners](github-runners.md) job.

Run from a checkout of fact, `fact runner` runs each version from a pin of that checkout, without its LFS files or UI.

### An installed runner

A runner installed with uv needs no checkout. Each fact version it runs is a venv at `<data_dir>/versions/<sha>/.venv`, holding only `fact-cli`, `fact-worker`, `fact-sdk` and `fact-core` at that SHA.

Why: the machine then holds only what a runner needs, with no API, UI or LFS files.

The installed `fact` is a thin launcher. It runs `fact runner --in-version` from the current version's venv, which exits when another version becomes current; the launcher starts it again from the new one, and it adopts the workers.

Before any version is installed, the launcher supervises by itself. Every process it starts reads the launcher's settings (`FACT_CONFIG`).

`fact runner update` (`runner_update.py`) replaces the launcher itself, while runs go on. It installs the API's version as one of those venvs first, then stops the service's launcher and supervisor alone (`runner_stop.py`), and that version's `fact` runs `uv tool install` and starts the service again, whose supervisor adopts the workers: no step starts again. When the swap fails, the service starts again all the same. Why from another venv: Windows locks a running program's files, so on Windows the command also exits first, and the rest goes on in the same window. It reads `fact.yaml` as plain YAML, since a file this older `fact` refuses is a reason to update.

`join`, `configure` and `status` compare the commit uv recorded (`direct_url.json`) with the one `GET /api/v1/version` names, and say so when they differ (`runner_version.py`). An API that does not answer says nothing.

`fact --help` hides every command but `runner` where fact is installed without a checkout (`main.py`).

A version is installed in `.installing-<sha>` and renamed once complete, so a half install is never taken for a version. One install runs at a time, under the file lock `versions/.install.lock`: `fact runner update` installs the factory's version while the service's supervisor may be installing the same one, and a second install would delete the first's `.installing-<sha>` as one a stopped runner left. The folder carries the whole SHA uv installed, so a version named by a build id's 12 characters is found again.

uv installs each version with a cache of fact's own, `<data_dir>/versions/.uv-cache` (`version_cache.py`), never the user's. Why: installing from git leaves a checkout, built wheels and the wheels unpacked from them (`archive-v*`, linked from the built ones) of each commit in uv's cache, which uv removes only with the whole cache.

A drained version goes once its workers have exited, with everything only it used ([What a runner removes by itself](#what-a-runner-removes-by-itself)).

It connects to the Temporal that `GET /api/v1/version` names (address, certificate name, CA certificate) unless its own settings name a `temporal.address`. Why: none of that is secret and fact knows it, so nobody copies it to the machine.

### What a runner removes by itself

A runner removes what drained versions and ended runs leave, with nobody at the machine and no database (`drained_cleanup.py`, `leftovers.py`). This works the same in an installed runner and in one run from a checkout, for what each holds, except the kept sandboxes below.

Once a generation is drained and none of its workers is alive, the supervisor deletes its record. A pass then removes what no remaining generation names:

- the version's code: an installed runner's venv (`versions/<sha>`), or the factory pin of a checkout, followed by `git worktree prune`;
- its project versions' checkouts (`pinned/projects/<project>/<sha>`);
- its workers' logs;
- in uv's cache, the checkout, built wheels and unpacked wheels of each commit no installed version, and no install under way, is;
- the harness and betterleaks volumes and the sandbox images no remaining version uses. An installed runner has no factory pins: what keeps those volumes is the versions installed, their SHAs and the betterleaks version each pins.

What stays is what the remaining records name, the current version (`versions/current`, `pinned/current`: a checkout `fact use` made current is never removed), the version the supervisor runs from and the builds of live processes. An image or volume a drained version shares with a remaining one stays. Every rule is `fact cleanup`'s, shared with it (`cleanup_pins.py`, `cleanup_logs.py`, `sandbox_versions.py`).

A version, pin or checkout that no record names yet is kept for an hour after it last changed. Installing or preparing a version touches it, even when it is already there, and so does a worker that reuses a project checkout. A sandbox image built within the hour stays too.

Why the hour: a version being installed, or prepared again for a rollback, is not recorded yet. Another factory on the same machine may also be loading an image this one no longer names.

A runner also removes the workspace of each run that ended over 7 days ago: its folder, container and volume (`ended_workspaces.py`). It asks `POST /api/v1/runner/ended-runs` about the runs it holds a workspace of. The API names those of the runner's own pools that ended, and when, by its own clock. A run it does not name (open, unknown, another pool's) keeps its workspace, as does every run while the API cannot be asked.

An installed runner also removes each kept sandbox by itself, with no call to the API (`kept_sandboxes.py`): what carries the label `fact.run` (a run's containers and volume) or `fact.light` (a shared light container and its volume), once no run going on the runner holds it and it has been idle for 3 days. A name without the label is never enough.

- **Held** is read from the slots files (`run/slots/`) of the generations left. A shared light container is held by the runs whose session folders it has. When a slots file cannot be read, every sandbox stays. The worker frees the slot of a run that ended without a teardown within the hour ([runners](runners.md#slots-on-the-machine)), so a failed run does not hold its sandbox for ever.
- **Idle** counts from the container's last state change: made, started or ended, whichever is latest. A shared light container's counts from its last session too, and a volume's without a container from when it was made.
- A shared light container goes under the lock its start takes, so no session starts in it meanwhile. One whose lock is taken waits for the next pass.

Only an installed runner does this. Why: a runner run from a checkout is on a developer's machine, where another factory's runs may share its Docker, and their slots are in another data folder.

Last in the pass, on [rootless Docker](../spec/connecting-a-runner.md#docker-on-a-linux-server) alone, it prunes Docker's build cache (`build_cache.py`), as the worker does after it built images ([sandboxes](sandboxes.md#built-again-after-a-week)). It is two `docker builder prune --force` (`fact.core.docker_build_cache`): what went unused for a week, then the oldest beyond 20 GB, with the size flag the installed Docker names in its help (`--max-used-space`, else `--keep-storage`). Why two: Docker applies the limits of one prune together, so it would keep old records while the cache is under 20 GB. Docker Desktop's and a system daemon's cache is never pruned.

Each removal, and each prune that freed something, is logged with the space it freed.

The supervisor deletes records on its loop. The removals run in a thread of their own, one pass at a time, every 10 minutes and as soon as a generation was forgotten. A slow removal therefore holds neither the loop nor a new version's start. Heartbeats are the workers' own.

A pass that fails is logged, and the next one tries again. A removal renames first, so what a pass cut short is never taken for a version. One Windows refuses, a file still in use, is logged and tried at the next pass. With Docker not running, the rest goes on, and the Docker part waits for a later pass.

### The runner home

The runner home is `FACT_DATA_DIR`, else `%LOCALAPPDATA%\fact` on Windows, `~/Library/Application Support/fact` on macOS, and `$XDG_DATA_HOME/fact` or `~/.local/share/fact` on Linux. An installed `fact` takes it as its data folder.

- `fact.yaml`: the API's URL, `runner.slots` and `runner.harnesses` for the whole machine, and `runner.pools`, each entry naming the variable of its token. It never holds a token.
- `.env`: the pool tokens, `FACT_POOL_TOKEN_<n>`, and the secrets every pool shares.
- `pools/<project>.<pool>.env`: a pool's own secrets.
- `codex/auth.json`, or `pools/<project>.<pool>/codex/auth.json` for one pool alone: a Codex login, which Codex refreshes in place ([harness adapters](harness-adapters.md#sign-in-and-configuration-1)).

A harness's secret is read from the pool's file, then `.env`, then the environment.

The runner reads the home again within a second of a change to `fact.yaml`, `.env` or `pools/*.env` (it looks at their modification times every second, and reads them every minute whatever they say), so hand edits work too, and one that does not read changes nothing. A runner started from a checkout reads the checkout's `fact.yaml` unless `FACT_CONFIG` points at the home.

### Joining and leaving a pool

`fact runner join` checks that the API takes the token for the pool's project, and that this machine reaches Temporal over TLS, before it writes anything. The API does not say which pool of the project a token is for: a token of another of its pools passes here, and the runner's calls are refused later.

With a person at the terminal, and no `--yes`, it then asks how the machine runs the pool, its slots, which harnesses it runs and how each signs in (`runner_setup.py`, `runner_sign_in.py`; the prompts are Questionary's, `prompts.py`). Each secret is written as it is given; the pool and the harnesses (`runner.harnesses`) only at the end, so Ctrl-C joins nothing.

No harness is ticked on a machine's first `join`; later, those it runs are.

For each harness ticked it asks a subscription or an API key, saying which suits which machine. A sign-in the machine has is named, and kept unless the person says no. Pi has no subscription: it asks for the model provider, then its key. The API names no secret a project needs, because a workflow picks its harness from what the machine has.

A session signs in with the subscription when the machine holds both, so a Claude Code API key given in a token's place ends the token's use: it is removed from `.env`, or, for a key given to one project alone, set empty in the pool's own file, which leaves the other pools the shared token. For a Codex API key, it offers to remove a login already there, but never the shared one for a key of one pool alone: `pools/<project>.<pool>/codex/shared-login-unused` then keeps that pool from it (`fact.core.runner_home.shared_login_unused`), until its own key is removed or replaced by one for every pool or by an `--env-file` without one. Why not an empty login file: Codex empties its own for a moment as it refreshes it.

For Claude Code it runs `claude setup-token` in the same terminal, and the person pastes the token. Why not read it from the command: it draws its own screen, which another program reads badly, on Windows above all.

For a Codex subscription, a ChatGPT plan, it says that the account must allow device code login, then runs `codex login --device-auth` in the same terminal, installing Codex first when the machine lacks it (`codex_login.py`). The login is for every project, or for this pool alone.

The command runs in a Codex home of its own inside the runner home, removed afterwards, and only `auth.json` is kept. Why not straight in `codex/`: containers can write that folder, so Codex would read there a configuration an agent left, on the machine itself. A login that fails also leaves the one before.

It writes the token, then the entry, then installs and starts the user service. A runner already running takes the pool within seconds, and nothing is installed: `join` waits up to 15 s for the pool to be connected, then shows the status, or says it is not connected yet and names the service log. With no runner running, it waits up to 180 s when asking, since a first start installs a version. `--no-service` runs the runner in the foreground.

On Linux, `join`, and `configure` when it asks or is given `--type docker`, take a `docker` pool only on rootless Docker or Docker Desktop (`runner_docker.py`). On a system daemon, both print the steps that set rootless Docker up and refuse the pool: when asking, the person checks again, runs without a sandbox or stops there, which leaves the pool's entry as it was; without questions the command fails. Docker that does not answer is not refused: the pool may be joined, and no task runs until Docker is there. How Docker runs is read from one `docker info` (`fact.core.machine_docker`), and the steps are the text files of `core/src/fact/core/rootless_docker/`. The UI's Connect a runner shows the same files: `web/src/lib/runner-setup.ts` imports them, so the UI's build needs that folder beside `web/` (`docker/api.Dockerfile`, `docker/demo.Dockerfile`).

When that Docker is rootless but cannot apply the CPU, memory or process limit, `join`, `configure` and `status` name the limit and print the `sudo` commands that give the account's own `user@<uid>.service` the controllers.

`fact runner configure` asks first what to configure, with what is set as the defaults: **All pools**, the default, or one pool joined. `configure <project>/<pool>` goes straight to that pool.

- **All pools** (`MachineSetup` in `runner_setup.py`) asks the slots, the harnesses and how each signs in, and keeps a sign-in for every pool: `.env`, or the runner home's Codex login. A pool's own sign-in stays and still wins for it. A machine never asked its harnesses has those it can sign in ticked, for one pool alone too. A harness unticked keeps its secrets.
- **A pool** (`PoolSetup`) asks how this machine runs it, offers a `local` one the installs it lacks, then says for each harness the machine runs where the pool gets its sign-in. The person keeps that, gives one for this pool alone, or removes its own to use the shared one again. Claude Code and Pi read the same `ANTHROPIC_API_KEY`, so removing it for one removes it for both.

With an option `configure` changes that alone and asks nothing, as does `join` for what its options give. `--slots` needs no pool. `--type` and `--env-file` change the pool named, else the only one joined, else the one the person picks; without a terminal the command fails and names the pools.

#### Setting up `fact dev`'s runner

With `--dev`, `join` and `configure` set up `fact dev`'s own runner. They ask the same questions, but write to the checkout they run from (`runner_dev_home.py`): the pools, slots and harnesses to `fact.local.yaml`, the tokens and secrets to `.env`. Only the `runner` section of `fact.local.yaml` is written again; its other lines stay as they are, comments included. Codex's login stays in the runner home's folder, where every runner of the account reads it.

They differ from the plain commands so:

- the API is the settings' own, and no service is installed or started: `join` waits up to 90 s for the pool to connect, as `fact dev` starts its runner for the first one, which takes a minute more without a GitHub App;
- `fact dev` must be running, from this same checkout (its lock file names it); otherwise they say so and change nothing. Why the same: each write replaces the pins' copies, so another worktree's `.env` would take the place of the factory's;
- a sign-in is for every local project, so `--env-file` is refused and `configure --dev` asks only how a pool runs;
- any Docker is taken, a system daemon on Linux included.

`fact runner leave` refuses while the pool has runs going on, unless `--force`, because they reach the API with its token and would fail.

It removes the entry first, waits up to 150 s until no heartbeat lists the pool (a running runner drops it within seconds), then revokes the token, and only then drops its variable. Why that order: one invalid token refuses the runner's whole call, so revoking first would cut its other pools off.

`leave` keeps the pool's env file and its own Codex login, which a person gave.

`fact runner status` shows the service, the machine's slots, and per pool whether it is connected, its runs, how each harness signs in, with the command that fixes a missing one, the secrets its project's scripts name and the machine lacks, with the files to set them in, and for a `docker` pool how Docker runs, with the steps to take when it is a system daemon or cannot apply a limit. It reads the newest heartbeat on disk the API took, the advertising generation's, which counts the whole machine, as no API route gives a runner its own connection.

### The user service

`join` installs the runner as a service of the user, never of the system, because Docker Desktop and the Claude login are the user's. It starts at sign-in and again about 10 s after each exit.

It runs `fact runner --service-home <home>` and writes to `<home>/run/runner-service.log`, kept as `.log.1` past 10 MB. `fact runner start` and `stop` work it; a stopped one starts again at the next sign-in. `stop` waits for the runner to end, ends its workers, then tells the API (`DELETE /runner/heartbeat`), which shows it disconnected at once.

- **Linux**: the `systemd --user` unit `fact-runner.service`, with lingering enabled, best effort, so it also runs without a session. Its `KillMode=process` has a stop end the launcher alone; systemd's default would end every process of the unit, workers too. `update` and `stop` add it in place to a unit written without it, then `daemon-reload`, so the running service's next stop follows it. After a `su` or `sudo -u`, `fact` points `systemctl` at the user's own systemd, or fails naming the `loginctl enable-linger` command to run. A failed install leaves no unit behind. Starting the service also starts the user's systemd and enables the unit, so one that an interrupted install left recovers.
- **macOS**: the LaunchAgent `dev.sofact.runner`. Stopping it ends the launcher and its process group, the supervisor; each worker has a session of its own.
- **Windows**: the Scheduled Task `fact-runner`, at logon, with the user's own token and no time limit. Its XML is kept in `<home>/run/`.

On Linux and macOS the service carries the `PATH` of the shell that installed it, so the runner finds `uv`, `git` and `docker`.

On Windows the task's process keeps the runner itself, because Task Scheduler restarts a task that fails to launch, never one whose program exits. It runs under `pythonw.exe`, so no console opens, and starts the runner with a hidden console that its child programs share. A job object ends the launcher and supervisor with the task. It lets a process break away, as each worker asks to, so the workers outlive it.

Stopping the service ends the launcher and its supervisor, never the workers, on every platform (`runner_stop.py`). The workers run detached and recorded in `<home>/run/`, so the next supervisor adopts them. That is what lets `update` swap the launcher under runs going on. `stop`, `service uninstall` and `uninstall` then end the workers themselves, by their stop files as `fact shutdown` does, once the supervisor is gone. A supervisor whose launcher is gone, but still busy (installing a version), is ended by the command rather than waited for; one whose launcher lives was started in a terminal and is left to it.

`fact runner uninstall` refuses while a pool has runs going on, unless `--force`, and while a runner still runs on the home once the service is stopped. It removes the service, revokes every pool token in `.env`, and deletes the home after asking.

A token it cannot revoke is named, to remove in its project's Settings. It prints the last step, `uv tool uninstall fact-cli`, as a running program cannot delete itself on Windows.

## `fact cleanup`

`fact cleanup` removes what old versions and ended runs leave, and is safe at any time. Each line it prints says `removed`, `would remove` or `kept`, and why. `--dry-run` changes nothing, and it exits 1 when something could not be removed.

`--older-than <duration>` (a number with `s`, `m`, `h`, `d` or `w`) only filters by time: it keeps the files and sandboxes of runs that ended more recently, and changes nothing else.

### Old versions

It keeps the newest generation, each older one with a live worker or with a version Temporal reports current, ramping or draining, and every older one while Temporal cannot be asked. A call Temporal answers with a passing error (unavailable, resource exhausted, deadline exceeded, aborted), as a server that just started does while its system workflows catch up, is asked again within that version's own 10 seconds, so it never stands for "cannot be asked" (`fact.core.version_drainage`).

For the others it deletes the Temporal versions, then the generation record, then each pin that no kept generation, `pinned/current` or live process names. A pin is renamed `.trash-<sha>` before it is deleted.

While the factory is off, cleanup starts Temporal itself on `temporal.db`, alone and on a free port, and stops it at the end (`fact.cli.cleanup_temporal`). It holds the `fact dev` lock meanwhile, as two servers must never open one database. `--dry-run` takes no lock and runs the server on a copy of the database in a temporary folder. When it cannot start one (`temporal` not on PATH, an address on another machine), it says why and keeps every older generation.

A version with an open workflow pinned to it is kept whatever its drainage status. Why: Temporal refreshes the status every few minutes, and a server that just started may answer that it does not know a version.

A version Temporal refuses to delete keeps its whole generation for the next cleanup. Cleanup says why. A delete Temporal does not answer within 5 seconds is asked again, for at most 30 seconds in all, since a server that just started can leave one unanswered. Temporal does so for about five minutes after the version's workers stopped polling.

A generation whose versions are all the newest's loses its record and pins, but not the versions it shares ([upgrades](upgrades.md)).

A pin no generation names is kept for an hour, since `fact use` or a starting worker may be building it. Project pins are also kept while a source-tree worker runs, as it records no generation.

The records of processes that have exited are removed only while no `fact dev` runs: a running one stops everything when a child's record disappears.

The worker logs of generations that are gone go too, with each `<name>.log.1` and a log over 50 MB whose process is not running (`fact.cli.cleanup_logs`).

### Ended runs

It deletes the artifacts and the step logs of every ended run, and keeps every row of the database. A reference to a deleted artifact answers 404. It reads the database directly, so it works without the API, and never touches an open run.

This is a factory on your own machine only. A hosted factory deletes a run's files by itself, 30 days after the run ended ([artifacts and streams](artifacts-and-streams.md#retention)).

It then removes what is left of those runs' workspaces and sandboxes: their folders in `workspaces/`, their containers and volumes, and each stopped shared light container whose session folders all belong to ended runs. A running one is left to its runner, which stops it once idle.

### Docker

It removes each sandbox image that no kept project pin names and no container uses (a project image's tag computed with the stock image of this checkout and of each kept factory pin, each of those stock images kept, [sandboxes](sandboxes.md#images-built-on-it)), and the harness and betterleaks volumes of versions that no kept factory pin nor this checkout uses. When one pin's betterleaks version cannot be read, every betterleaks volume is kept. With Docker not running, this part is skipped and said so.

An image is fact's only with both its label and a `fact-sandbox/` name. Why both: the label follows the image under any other name and into every image built from it.

Images are listed before the pins are read. A worker builds an image only once its pin exists, so a new image is never taken for an orphan.

It also removes what an interrupted run of fact's own Docker tests left over an hour ago: the containers of a `fact-test/` image, their volumes and the image (`fact.cli.sandbox_test_leftovers`). The database does not know their run ids, and an unknown run's sandbox is otherwise kept.

`fact cleanup` never prunes Docker's build cache: its records carry no label, so a prune would also remove the cache of other projects. A runner on rootless Docker prunes its own ([What a runner removes by itself](#what-a-runner-removes-by-itself)).

It removes each repository cache volume (`fact-repos-*`, labeled `fact.repos=true`) that no container mounts, running or stopped, and no open run can use. An open run's sandbox, its cache container and a shared light container each mount theirs. Every cache of a pool of a project with an open run (its own project or the one it works for, `fact.cli.retention.open_projects`) stays too, mounted or not.

A run's cache is unmounted from the end of its refresh, which removes the cache container, to the start of the sandbox or light container that clones from it. A cleanup in that gap would remove the filled cache, and the run's `docker run` would then make an empty volume of that name without fact's label, which no later cleanup or reset touches. The open runs are read after the volumes are listed, so a run queued before then is seen.

Mounts are listed once the ended runs' containers are gone, so a cache only they used goes in the same cleanup (a `--dry-run`, which removes no container, keeps it).

Why removing an unused cache is safe: the next run on its pool fills it again, so it costs that run time only. Docker refuses to remove a volume a container mounted since it was listed. A volume with the name but not the label is never touched.

## `fact reset`

`fact reset` wipes the factory's data: the database, `temporal.db`, `artifacts/`, `step-logs/`, `workspaces/`, `repos/`, `pinned/` and `run/`. It also removes every container, volume and sandbox image fact made, the repository cache volumes included.

It refuses while `fact dev` runs or a recorded process is alive, and asks first unless `--yes`.

It deletes the scheduled tasks' Temporal Schedules first, so a Temporal kept elsewhere stops firing them.

It prints what else it kept in the data folder. `.env` and the labels on GitHub stay, so a held issue stays held.

## `fact scheduler`

`on` and `off` switch the scheduler, in dev only: elsewhere they answer 404. Nothing ticks, as the API starts work on events ([scheduler](scheduler.md)).

`status` shows what the scheduler would do: per pool its priority, its cap (or `no limit`), the slots held, its pause and its connected runners, then the runs asking for a slot and the ready tasks in start order, with the background run a [kept start](scheduler.md#background-runs) goes to before its task, each with the pool it would get or why it waits.

`run-next` steps it once per project, even while it is off, and prints the run started with its link, or why nothing started.
