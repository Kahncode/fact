# Connecting a runner

How a person brings a machine to a project's pool, what is installed on it, and how it reaches the factory. The steps for a person are in the [connect a runner guide](../guides/connect-a-runner.md); what a pool is, in [runner pools](runner-pools.md).

## Connecting a runner

A project brings its own compute. No project runs on the factory's pools, which serve `_factory` alone.

A project runs only while its own runner is connected, so a new project's first run depends on this step.

A project admin connects a machine from the project's [onboarding](onboarding.md) or from the Runners section of its [Settings](ui-settings.md). **Connect a runner** makes a pool token and gives one command, `fact runner join`, which works on a new machine and on one already running a runner.

One machine often serves several projects, such as one person's keys and PC across their projects, so one runner joins the pools of any number of projects and holds one token per pool.

A runner's problem is its project's. A problem of the factory's own runners is a factory problem.

### What is installed

A runner needs only `fact-cli`, `fact-worker`, `fact-sdk` and `fact-core`: no checkout of fact, no `fact-api`, no UI and no LFS assets. `fact-harness` is installed in the sandbox.

The machine installs uv with uv's own one-line installer, then `fact-cli` with `uv tool install` from fact's repository at the commit the API runs, never `main`. That puts `fact` on the `PATH`.

fact ships no installer script: uv's is enough, and fact's own scripts are Python.

No package index or image carries the runner before 1.0.

The runner does not run in a container of its own. A container would have no `local` pool, would need workspace paths through a mounted Docker socket, and would not see the host's Claude login.

### A thin launcher

The installed `fact` is a launcher and is never upgraded.

Each fact version the runner runs is a virtual environment of its own in the runner home, holding the four packages at that version's commit. It is installed when the runner follows the API to it and removed once drained: [upgrades](upgrades.md).

A runner started from a checkout of fact runs each version from a pin of that checkout and never clones.

A runner also serves the factory project on its pools, for AI edit. It fetches the factory's commit once per version and loads the factory project's `.fact/` from it.

### The runner home

The runner home is the platform's user data folder: `%LOCALAPPDATA%\fact` on Windows, `~/Library/Application Support/fact` on macOS, `~/.local/share/fact` on Linux.

| File | Holds |
| --- | --- |
| `fact.yaml` | The API's address and `runner.pools`, one entry per pool |
| `.env` | The pool tokens, and the secrets every pool shares |
| `pools/<project>.<pool>.env` | Optional, any number of secrets for that pool alone, such as another Claude account |
| `versions/` | The fact versions it runs |

`fact.yaml` never holds a token. `join` writes each token to `.env`, and the pool's entry names the variable.

A harness's secret is filled from the pool's env file, then `.env`, then the runner's environment, the first that has it winning.

The runner reads these files again every minute, so joining or leaving a pool needs no restart. Hand edits work too, and one that does not parse changes nothing.

### Commands

These commands operate one machine. Everything else is the UI.

| Command | Does |
| --- | --- |
| `fact runner join --api <url> --pool <project>/<pool> --token <token>` | Adds the pool to the runner home, installs the service if missing and starts it. A runner already running takes the pool at its next read |
| `fact runner leave <project>/<pool>` | Removes the pool and revokes its token |
| `fact runner status` | The service, and for each pool whether it is connected, its slots and runs, and its missing secrets with the file to add them to |
| `fact runner start`, `stop`, `service install`, `service uninstall` | Operate the service |
| `fact runner uninstall` | Stops and removes the service, revokes every pool token it holds, and deletes the runner home after asking |

`join` takes `--type docker\|local`, `--slots`, `--env-file <path>` (copied to the pool's env file) and `--no-service` (runs in the foreground). It writes `type` only when the option is given.

`join` first checks the token with the API and that this machine reaches Temporal over TLS with its certificate checked. When the token is refused, or is not that pool's, nothing is written.

`leave` and `uninstall` refuse while a pool has runs going, unless `--force`. Those runs reach the API with the pool's token, so revoking it fails them.

`uninstall` also refuses while a runner still runs on the home after the service stopped, such as one in the foreground. It names any token it could not revoke, for the project's Settings.

`uninstall` prints the last step, `uv tool uninstall fact-cli`, since a running program cannot delete itself on Windows.

### A user service

The runner starts at sign-in and restarts when it exits: a Scheduled Task at logon on Windows, a LaunchAgent on macOS, a `systemd --user` unit with lingering on Linux.

It is a user service, not a system one, because Docker Desktop and the Claude login are the user's.

It stays one on a Linux server too. Both need root once, but a system unit would need it again for each start, stop and uninstall, so the runner's account, which has no sudo, could not manage its own runner.

On Windows no console opens.

The service finds `uv`, `git` and `docker` by the `PATH` of the shell that installed it.

An install that fails leaves nothing behind, so the next `join` installs it. `join` with a runner already running on the home installs nothing.

### A token is one runner

Each **Connect a runner** makes a token for one connection. The machine id of its first heartbeat binds it.

The same token from another machine is refused, with a message to connect that machine with a token of its own.

A runner in Settings is therefore a token, and **Remove** revokes it. There is no separate list of tokens.

A runner may revoke only the token it sends, so `leave` and `uninstall` leave nothing listed.

### The heartbeat

Each pool in a heartbeat carries its slots, the ids of the runs holding one on that machine, how the runner runs the pool and the runner's fact version. Settings shows each runner's runs from it.

**The heartbeat says what is missing.** It names the secrets the project's harnesses reference that resolve in neither env file, by name and never by value. Settings shows them, such as "Missing `CODEX_API_KEY`".

## How a runner connects

A runner opens outbound connections only, so it works behind NAT on any infrastructure.

It authenticates to the API with a pool token: long-lived, made by a project admin, scoped to the pool and bound to one machine.

It exchanges its pool tokens for a short-lived Temporal token that fact's API issues, and refreshes it before it expires. Temporal verifies that token against the keys fact publishes: [hosting](hosting.md).

The Temporal token names the namespaces of the projects whose pools the runner serves, and the factory's while AI edit runs on projects' pools. It allows polling and completing work there, never starting, signalling or terminating a workflow by API call.

The runner long-polls its queues on Temporal's public frontend over TLS. Temporal keeps the retries, heartbeats, timeouts and cancellation, so fact builds no polling API of its own.

Each project has its own namespace, so a runner sees only the work of the projects whose pools it serves.

### Where Temporal is comes from the API

The public frontend's address, the name its certificate is checked against and the authority that signed it are public, so the API's version route gives them and a person connecting a runner copies none of them.

An installed runner reads them at each start, so with each new version. A Temporal address in its own settings wins.

The authority's private key and the token signing key never leave the factory.

## Local dev runs the same split

`fact dev` starts a control worker for the factory's own work and a runner serving every local project's pool and hosting those projects' workflows. The runner starts without the App key's and the service token's variables.

The two processes share SQLite, the local artifact folder, the Temporal dev server and the local auth provider.

Nothing in the split is exercised only in the cloud.
