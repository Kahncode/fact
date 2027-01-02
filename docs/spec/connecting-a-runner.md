# Connecting a runner

How a person brings a machine to a project's pool, what is installed on it, and how it reaches the factory. The steps
for a person are in the [connect a runner guide](../guides/connect-a-runner.md); what a pool is, in [runner
pools](runner-pools.md).

## Connecting a runner

A project brings its own compute: the factory has none to lend ([fact never computes for a
project](../adr/2026-12-23-fact-never-computes-for-a-project.md)).

A project runs only while its own runner is connected, so a new project's first run depends on this step.

A project admin connects a machine at the end of the project's [onboarding](onboarding.md) or from the Runners section
of its [Settings](ui-settings.md). **Connect a runner** makes a pool token and gives one command, `fact runner join`,
which works on a new machine and on one already running a runner.

One machine often serves several projects, such as one person's keys and PC across their projects, so one runner joins
the pools of any number of projects and holds one token per pool.

A runner's problem is its project's.

### What is installed

A runner needs only `fact-cli`, `fact-worker`, `fact-sdk` and `fact-core`: no checkout of fact, no `fact-api`, no UI and
no LFS assets. `fact-harness` is installed in the sandbox.

The machine installs uv with uv's own one-line installer, then `fact-cli` with `uv tool install` from fact's repository
at the commit the API runs, never `main`. That puts `fact` on the `PATH`.

fact ships no installer script: uv's is enough, and fact's own scripts are Python.

No package index or image carries the runner before 1.0.

The runner does not run in a container of its own. A container would have no `local` pool, would need workspace paths
through a mounted Docker socket, and would not see the host's Claude login.

### A thin launcher

The installed `fact` is a launcher: what the runner runs is never its own code, so the runner follows the factory's
version with nobody at the machine.

The commands a person types do run the launcher's own code. They change with fact like everything else, so `fact runner
update` brings the launcher to the factory's version, and `join`, `configure` and `status` say when it is not there. Why
a command and not an update by itself: it is simple, the runner needs none, and a person is at the terminal whenever it
matters.

On such a machine `fact --help` lists `runner` alone. The other commands need a checkout of fact.

Each fact version the runner runs is a virtual environment of its own in the runner home, holding the four packages at
that version's commit. It is installed when the runner follows the API to it and removed once drained:
[upgrades](upgrades.md).

A runner started from a checkout of fact runs each version from a pin of that checkout and never clones.

A runner also serves fact's [built-in workflows](project-config.md#built-in-workflows) for each project it serves, at
the fact version it runs, whether or not the project's own workflows load.

### The runner home

The runner home is the platform's user data folder: `%LOCALAPPDATA%\fact` on Windows, `~/Library/Application
Support/fact` on macOS, `~/.local/share/fact` on Linux.

| File | Holds |
| --- | --- |
| `fact.yaml` | The API's address, `runner.slots` for the whole machine, and `runner.pools`, one entry per pool |
| `.env` | The pool tokens, and the secrets every pool shares |
| `pools/<project>.<pool>.env` | Optional, any number of secrets for that pool alone, such as another Claude account |
| `versions/` | The fact versions it runs |

`fact.yaml` never holds a token. `join` writes each token to `.env`, and the pool's entry names the variable.

A harness's secret is filled from the pool's env file, then `.env`, then the runner's environment, the first that has it
winning.

The runner reads these files again as soon as one changes, and any change to them applies without a restart: a pool
joined or left, the machine's slots, and a pool's type or sandbox limits. Hand edits work too, and one that does not
parse changes nothing.

It looks at their modification times every second (`fact.yaml`, `.env`, `pools/*.env`), and also reads them every minute
whatever the times say.

Why times and not a signal from the CLI: a hand edit applies as fast as `join`, and the CLI needs no way to reach the
runner. Why the minute too: a filesystem with coarse times can miss a change, and the cost is one read.

A read that changed the pools, the slots, a type or limits is followed at once by a heartbeat, and, for a pool joined,
by a config round that loads its project. A pool joined is connected and served within seconds, not at the runner's next
heartbeat (30 s) and config round (30 s).

Runs already going keep the type and limits they started with. Fewer slots never stop a run: the machine takes no new
one until it is under its new size.

### Commands

These commands operate one machine. Everything else is the UI.

| Command | Does |
| --- | --- |
| `fact runner join --api <url> --pool <project>/<pool> --token <token>` | Adds the pool to the runner home, installs the service if missing and starts it. A runner already running takes it within seconds, and `join` waits until it is connected |
| `fact runner configure [<project>/<pool>]` | Changes what `join` set: for all pools (the machine's slots, harnesses, shared sign-ins and usage reserves) or for one pool joined (how it runs, its own sign-ins), the current settings as the defaults. It needs no token, and takes the same options ([What `configure` asks](#what-configure-asks)) |
| `fact runner leave <project>/<pool>` | Removes the pool and revokes its token |
| `fact runner status` | The service, the machine's slots, the [usage reserve](runner-pools.md#the-usage-reserve) of each harness signed in with a subscription, how Docker runs and how each harness signs in, with the command that fixes a missing one, each said once, and for each pool whether it is connected, or that the API refuses the runner's calls, its pause and until when, [its runs and the state of each](#the-state-of-each-run), the secrets its project's scripts name and the machine lacks, and a harness's sign-in where it differs from the other pools' |
| `fact runner` | Runs the runner in the foreground. While one already runs on the home, it shows its status and how to stop it instead |
| `fact runner start`, `stop`, `service install`, `service uninstall` | Operate the service |
| `fact runner update` | Brings the installed `fact` to the factory's version while runs go on: it replaces the launcher, never the workers. From a checkout it refuses: git updates that one |
| `fact runner uninstall` | Stops and removes the service, revokes every pool token it holds, and deletes the runner home after asking |

`join` takes `--type docker\|local`, `--slots`, `--env-file <path>` (copied to the pool's env file) and `--no-service`
(runs in the foreground). It writes `type` only when the option is given.

`join` first checks the token with the API and that this machine reaches Temporal over TLS with its certificate checked.
When the token is refused, or is not that pool's, nothing is written.

`leave` and `uninstall` refuse while a pool has runs going, unless `--force`. Those runs reach the API with the pool's
token, so revoking it fails them.

`update` never waits for runs. It installs the new version first, then stops only the launcher and the supervisor it
runs, for the moment the installed `fact` is swapped. The workers running the runs come from their own versions and keep
running; the service started again adopts them, so no step starts again. When the install or the swap fails, the service
starts again with the same workers. Why not stop the whole service: on a busy machine there may never be a moment with
no run, and the update changes nothing the workers run. A runner started in a terminal is the exception: `update` asks
to stop it there first.

`stop`, `service uninstall` and `uninstall` end the workers too.

`uninstall` also refuses while a runner still runs on the home after the service stopped, such as one in the foreground.
It names any token it could not revoke, for the project's Settings.

`uninstall` prints the last step, `uv tool uninstall fact-cli`, since a running program cannot delete itself on Windows.

`stop` tells the factory the runner is going, so Settings shows it disconnected at once.

When a runner already runs, `join` waits until it is connected for the pool, up to 15 s, asking or not (`--yes`, no
terminal), then shows the status. Past that it says the pool is not connected yet and names the runner's log. A script
then sees the same as a person: the pool connected, or why not.

`leave` and `configure` do not wait: the runner applies the change within seconds.

### The state of each run

`fact runner status` lists under each pool the runs on this machine and those paused in that pool, one line each: its
task, its id and its state.

The state is the one the UI shows, in the same words ([a run's status](ui-runs.md#runs)): the API works it out once for
both, and the command never judges it from what the machine sees. A run waiting on a person or a review is on no
machine, so only the UI lists it.

```
jess/default: connected, docker, paused until 2026-12-30 04:01
  jess#359  60dde984  paused
  jess#336  9e030db4  running: Wait for CI
```

Why paused runs too, though they have left the machine: a pool's pause says nothing of its runs, since each first
finishes its step. A person who paused the pools to restart the machine reads here when every run has reached its pause.
The command states what is, and gives no advice on what to do.

The pause and the runs' states come from the API with the answer to the heartbeat. While the API does not answer, status
says so and shows the last ones with their time.

### What `join` asks

`join` sets the machine up by asking, in the terminal. Once the token is accepted, it asks in this order:

1. how this machine runs the pool, `docker` or `local`;
2. how many runs the machine takes at once, its slots, unless they are set already;
3. which harnesses it runs, Claude Code, Codex or Pi, none ticked by default: the machine offers what its owner has,
   such as Codex alone;
4. for each, a subscription or an API key, and its sign-in if the runner lacks it.

It ends with the same check as `fact runner status`.

Why in the terminal and not in the UI: the answers are the machine's own, the terminal sees what is already installed
and set, and the person is there already.

Slots belong to the machine and every pool it serves [shares them](runner-pools.md#a-machines-slots-are-shared-fairly).
Joining another pool says with how many projects they are shared instead of asking again, and `configure --slots`
changes them.

The number it suggests comes from the machine alone: one per CPU or one per 2 GB of memory, whichever is fewer, and at
least 1. A pool's cap is the project's and counts every runner, so a runner may have more slots than it; the question
says the cap still applies, and where it is set.

Why not the sandbox limits (4 CPUs, 8 GB): they are ceilings, not what a run uses, and an agent mostly waits on its
model. The person knows what their project's builds and tests need, and changes the number.

A harness missing from the machine is installed only where it is needed: on a `local` pool, or Claude Code to make its
token, since the sandbox image has them all. `join` shows the official install command and runs it once the person
agrees.

Docker missing or stopped is said with what to do about it, then Check again, Run without a sandbox, or Finish anyway.
`join` never installs Docker.

Quitting halfway keeps the secrets already given and joins no pool. The same command again asks only what is left.

Every question has a default that Enter accepts, and an option already given is not asked. With `--yes`, or without a
terminal, it asks nothing: scripts work as before, and slots never set are 1.

For each harness ticked, `join` asks whether it signs in with a subscription or an API key. It recommends a subscription
on a person's own machine, a flat price of which the [usage reserve](runner-pools.md#the-usage-reserve) leaves them a
share, and an API key on a server or a machine nobody watches, billed per call with no windows.

| Harness | Subscription | API key |
| --- | --- | --- |
| Claude Code | `join` runs `claude setup-token`, which prints the token to paste | `ANTHROPIC_API_KEY` |
| Codex | `join` runs `codex login --device-auth` into the runner home | `CODEX_API_KEY` |
| Pi | none | its provider's key |

A secret is typed or pasted hidden. Only a secret's form is checked, such as a paste cut short: a call to the provider
would need code for each one. It goes in the shared `.env` by default, or in the pool's own file when the person says it
is for this project alone. A secret the shared file already has is named, and kept unless the person replaces it. No
value leaves the machine ([ADR](../adr/2026-12-03-secrets-come-from-the-runner-fact-stores-none.md)).

The API sends no list of the secrets a project needs: a workflow chooses its harness from what the machine has, so no
such list exists. Each harness value says how it signs in, and `join` asks for that.

The machine alone decides its slots. Settings shows them with the command that changes them, and cannot set them.

`join` never asks for admin rights and creates no account: on a server, the UI gives those commands to copy.

### What `configure` asks

`configure` asks first what to change: **All pools**, the default, or one of the pools joined, listed by name. The menu
shows even with one pool joined, as All pools is what a person mostly wants.

```
What to configure?
> All pools        slots, harnesses, sign-ins and usage reserves shared by every pool
  acme/default
  acme/gpu
```

**All pools** is the machine's own settings, asked in this order:

1. its slots, the current number as the default;
2. which harnesses it runs, those signed in already ticked, and their installs as `join` offers them;
3. for each harness ticked, a subscription or an API key and its sign-in, as `join` asks them, kept for every pool: a
   secret in the shared `.env`, a Codex login in the runner home. A sign-in the machine has already is named, and kept
   unless the person replaces it. It does not ask which projects a sign-in is for: one given here is for every pool;
4. for each harness that then signs in with a subscription, its [usage reserve](runner-pools.md#the-usage-reserve): the
   share of each of its provider's windows left to the person, in percent, the current ones as the defaults: five-hour
   and weekly for Claude Code, five-hour, weekly and monthly for Codex. Each question says at what use the runner
   pauses, such as 90% for a reserve of 10%. A harness with an API key has no window, so it is not asked.

`join` does not ask the reserves: the defaults suit a first runner, and it names `configure` as what changes them.

**A pool** is what belongs to that pool alone:

1. how this machine runs it, `docker` or `local`, with the same Docker and git LFS checks as `join`; turning it `local`
   offers the installs of the harnesses the machine runs that it lacks;
2. its own sign-ins, beside `pools/<project>.<pool>.env`. For each harness the machine runs, it says where the pool gets
   its sign-in now, shared, its own or none, and the person keeps that, gives one for this pool alone (a subscription or
   an API key, as `join` asks), or removes the pool's own one to use the shared one again.

Why the split: slots, harnesses and most sign-ins are the machine's, shared by every pool, and a pool's own sign-in is
the exception, such as another Claude account. Asking them per pool made a person pick a pool to change what is not the
pool's, and ask each secret's scope every time. Why the menu and not two commands: a person sees at once both what is
shared and each pool, and picks.

`configure <project>/<pool>` goes straight to that pool, and `configure --slots <n>` alone to the machine's slots,
asking nothing else. `--type` and `--env-file` need a pool: the one named, else the only one joined, else the person
picks one, and without a terminal `configure` names the pools to choose from. A harness unticked keeps its secrets.

`join` stays one flow: it asks for the pool and the machine together, as a first join must set both.

### A user service

The runner starts at sign-in and restarts when it exits: a Scheduled Task at logon on Windows, a LaunchAgent on macOS, a
`systemd --user` unit with lingering on Linux.

It is a user service, not a system one, because Docker Desktop and the Claude login are the user's.

It stays one on a Linux server too. Both need root once, but a system unit would need it again for each start, stop and
uninstall, so the runner's account, which has no sudo, could not manage its own runner.

On Windows no console opens.

The service finds `uv`, `git` and `docker` by the `PATH` of the shell that installed it.

An install that fails leaves nothing behind, so the next `join` installs it. `join` with a runner already running on the
home installs nothing.

### Docker on a Linux server

On a Linux server, Docker runs rootless: the runner's account has a Docker daemon of its own, which runs as that
account. It builds the images and starts the runs, but reaches only what the account can read. Someone who escapes a
run's container lands in that unprivileged account, not as root.

Why not the `docker` group: it reaches the system daemon, which runs as root, so whoever takes over the runner's account
owns the whole server. The runs' containers are hardened already ([sandboxes](sandboxes.md)); the runner around them was
the gap.

**An installed runner on Linux runs a `docker` pool only on rootless Docker** or Docker Desktop, a server and a person's
own Linux computer alike. `join` and `configure` refuse a `docker` pool while the machine's Docker is a system daemon,
and print the steps that set rootless up: the same two blocks as the panel, with the same comments, so one text guides a
person wherever they meet it. `status` says the same. Why required and not a default: fact's sandbox needs nothing a
root daemon gives, so supporting both would be a second setup to document, test and get wrong, for no gain. Docker
Desktop's virtual machine is a boundary of its own, and belongs to the user.

`fact dev`'s runner, the tests and [GitHub runners](github-runners.md) take any Docker: the first two run on a
developer's own machine, the last on a virtual machine thrown away after the run.

What rootless costs, none of which a run uses: a run's network goes through a user-space stack and is slower, and a
container cannot get real root on the host (`--privileged`, mounts), which fact's sandbox never gives anyway.

fact never touches a system Docker the server may already have: it does not stop it, and does not put the runner's
account in the `docker` group. Another service of the server may use it. The two daemons see nothing of each other, so
the runner's containers, images and volumes are seen only from the runner's account (`sudo -iu <account> docker ps`).

The runner reaches its daemon as any `docker` command of the account does: Docker's setup tool makes the rootless daemon
the account's current CLI context, so fact has no setting for the daemon's address.

The person sets it up, with the commands of [Connect a runner](ui-settings.md#connect-a-runner), as they set up the
account: `join` never installs Docker. **Prepare the server** adds, with `sudo`, Docker's rootless packages and, where
the system restricts unprivileged user namespaces (Ubuntu 24.04 on), the AppArmor profile rootless Docker needs. The
commands are for Debian 12 and Ubuntu 22.04 on.

The panel holds only what every machine needs. A fix that only some machines need is printed by the check that finds it
missing, on that machine: the CPU, memory and process controllers the sandbox limits need, which systemd hands to user
sessions by itself on Debian 13 and Ubuntu 24.04, are given to the runner's account alone (`user@<uid>.service.d`),
never to every user. The AppArmor profile is the exception, behind its check: Ubuntu 24.04 is the most common new
server, and Docker's setup tool fails there without it. Why: a person runs as root what they are given, and every line
that changes nothing on their machine, or changes it for everyone, is one more to wonder about. The account's own block
runs Docker's rootless setup tool, before fact is installed.

**The sandbox limits are checked at setup.** `join`, `configure` and `status` check that the machine's Docker can apply
the CPU, memory and process limits, and when it cannot, print the `sudo` commands that give the runner's account the
controllers, with what they do. A run never starts without its limits: a `docker run` refused for one names the same
command.

The check is on the machine alone: the heartbeat does not carry how Docker runs, and the runner itself refuses nothing.
Why: `join` already refuses a system daemon, so a runner ends up on one only when its owner changes Docker afterwards,
too rare for a field, a refusal and a row in Settings.

fact has no command to move a runner from a system daemon to rootless. Its owner stops it, sets rootless up for the same
account with the panel's commands, takes the account out of the `docker` group and starts it again: the runner home
keeps its pools and tokens, and the images are built again in the new daemon.

### A token is one runner

Each **Connect a runner** makes a token for one connection. The machine id of its first heartbeat binds it.

The same token from another machine is refused, with a message to connect that machine with a token of its own.

A runner in Settings is therefore a token, and **Remove** revokes it. There is no separate list of tokens.

A runner may revoke only the token it sends, so `leave` and `uninstall` leave nothing listed.

**A revoked token ends its own pool, never the runner.** **Remove** in Settings and [deleting the
project](ui-settings.md#deleting-a-project) revoke tokens. The API then refuses that pool alone, whatever other tokens
the runner sends, and tells the runner which pool it is. The runner removes the pool from its home by itself, logs why,
and goes on with the others. It keeps the pool's env file and Codex login, as `leave` does. Why by itself: whoever
revokes a token is often not at the machine, and one project must not stop the others' work.

Only the API saying that the token is revoked removes a pool. An API out of reach or failing, or one that refuses the
runner for another reason, changes nothing on the machine: a mistake there would cost every runner its setup. A pool
joined again with a new token stays.

A runner left with no pool stays up, idle, and serves the next pool joined.

### The heartbeat

A heartbeat carries the machine's slots and the free ones. Each pool in it carries the ids of its runs holding one on
that machine, how the runner runs the pool and the runner's fact version. For a pool whose project does not run on the
machine, it says whether the project is loading, failed to load or stopped, and why ([project
problems](project-problems.md)). Settings shows each runner's runs from it.

**The heartbeat says how each harness signs in.** For each harness the machine runs, the ones ticked in `join`, it says
`subscription`, `api key` or `missing`, never a value. `fact runner status` and the runner's row in Settings show them,
such as "Codex: missing".

Why the machine's list and not the project's harnesses: a workflow chooses its harness at each call from what the
machine has, so no list of the harnesses a project needs exists.

## How a runner connects

A runner opens outbound connections only, so it works behind NAT on any infrastructure.

It authenticates to the API with a pool token: long-lived, made by a project admin, scoped to the pool and bound to one
machine.

It exchanges its pool tokens for a short-lived Temporal token that fact's API issues, and refreshes it before it
expires. Temporal verifies that token against the keys fact publishes: [hosting](hosting.md).

The Temporal token names the namespaces of the projects whose pools the runner serves, and no other. It allows polling
and completing work there, never starting, signalling or terminating a workflow by API call.

The runner long-polls its queues on Temporal's public frontend over TLS. Temporal keeps the retries, heartbeats,
timeouts and cancellation, so fact builds no polling API of its own.

Each project has its own namespace, so a runner sees only the work of the projects whose pools it serves.

### Where Temporal is comes from the API

The public frontend's address, the name its certificate is checked against and the authority that signed it are public,
so the API's version route gives them and a person connecting a runner copies none of them.

An installed runner reads them at each start, so with each new version. A Temporal address in its own settings wins.

The authority's private key and the token signing key never leave the factory.

## Local dev runs the same split

`fact dev` starts a runner itself, beside Temporal, the API, the foreman and the UI. It serves the pools joined with
`fact runner join --dev` and hosts their projects' workflows, from the code `fact dev` runs, uncommitted changes
included. The runner starts without the App key's and the service token's variables.

It and the API share SQLite, the local artifact folder, the Temporal dev server and the local auth provider.

Nothing in the split is exercised only in the cloud.

### `fact dev` sets itself up

At a terminal, `fact dev` checks what it needs before it starts anything, and asks only about what is missing. With
everything there it asks nothing.

1. **Tools.** Temporal is the one on the `PATH`, else the pinned one of `~/.fact/tools`; with neither, `fact dev` offers
   to install the pinned one there. pnpm missing is said with its fix, then Check again.
2. **The GitHub App.** Its ID and the path of its private key, checked by loading the key. The person may leave it for
   later: `fact dev` starts without it and says so in one line at each start.

`fact dev --configure` asks again about what is set too, the current values as the defaults. Without a terminal it asks
nothing: a missing tool stops it, naming the fix.

`--pinned` and `--follow` ask before they start the pinned version, never from inside it.

The runner is not asked about here. With no pool joined, `fact dev` starts without a runner and points to Connect a
runner.

### Connecting a local project

A project added to a local factory is connected as a hosted one is, once: **Connect a runner** makes a token and gives
one command, run from the checkout of fact.

```
uv run fact runner join --dev --pool <project>/<pool> --token <token>
```

`--dev` sets up `fact dev`'s own runner. It asks what `join` asks, checks the token with the local API, and installs no
service. The runner serves the pool within seconds, the first one or one more, without a restart of `fact dev`, and
again at each later start. `fact runner configure --dev` changes the answers.

Why not the plain `join`: it would set up a second runner, a service that starts at sign-in even with `fact dev` off,
runs committed versions only, and joins one factory, so not the hosted one too.

Why `fact dev` does not make the tokens by itself: it would save one paste per project, for a path that exists only
locally. This one is the path every person takes.

With `--dev`, a sign-in is for every local project: it asks no scope. Any Docker is accepted ([Docker on a Linux
server](#docker-on-a-linux-server)).

### Where a machine's own settings go

| File | Holds |
| --- | --- |
| `fact.yaml`, committed | The defaults every factory shares. No pool, no slots, no project |
| `fact.local.yaml`, git-ignored | This machine's: slots, harnesses, pools, and any setting its owner overrides |
| `.env`, git-ignored | Secrets: the pool tokens, the harnesses' sign-ins, the GitHub App's ID and key path |

No command of fact writes to `fact.yaml`. A pinned factory has its own copy of the two ignored files, and what `--dev`
or `--configure` changes reaches the versions that are running too.

A new local factory starts with no project: a person adds each in the UI.

## Still open

- The rootless setup commands are drafts until the first setup on a real server confirms them: [rootless Docker for a
  runner](../research/rootless-docker.md), To confirm on the first setup.
