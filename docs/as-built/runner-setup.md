# Setting up a runner

What `fact runner join`, `configure`, `leave` and `status` read and write on a machine, and how `--dev` does it for
`fact dev`'s runner. The processes behind it are in [the factory CLI](factory-cli.md#fact-runner), the steps for a
person in [Connect a runner](../guides/connect-a-runner.md).

## The runner home

The runner home is `FACT_DATA_DIR`, else `%LOCALAPPDATA%\fact` on Windows, `~/Library/Application Support/fact` on
macOS, and `$XDG_DATA_HOME/fact` or `~/.local/share/fact` on Linux. An installed `fact` takes it as its data folder.

- `fact.yaml`: the API's URL, `runner.slots` and `runner.harnesses` for the whole machine, `runner.pools`, each entry
  naming the variable of its token, and the usage reserves, `claude.reserve` and `codex.reserve`. It never holds a
  token.
- `.env`: the pool tokens, `FACT_POOL_TOKEN_<n>`, and the secrets every pool shares.
- `pools/<project>.<pool>.env`: a pool's own secrets.
- `codex/auth.json`, or `pools/<project>.<pool>/codex/auth.json` for one pool alone: a Codex login, which Codex
  refreshes in place ([harness adapters](harness-adapters.md#sign-in-and-configuration-1)).

Every edit of `fact.yaml` or `.env`, by a command or by the runner itself, holds the home's lock, `.runner-home.lock` in
its data folder, from its read to its last write (`Home.editing` in `fact.core.runner_home_files`). Why a file lock: two
generations of the runner share one home, and an edit made from an old read would put back what the other removed.

A harness's secret is read from the pool's file, then `.env`, then the environment.

The runner reads the home again within a second of a change to `fact.yaml`, `fact.local.yaml` (a checkout's, under `fact
dev`), `.env` or `pools/*.env` (it looks at their modification times every second, and reads them every minute whatever
they say), so hand edits work too, and one that does not read changes nothing. A runner started from a checkout reads
the checkout's `fact.yaml` unless `FACT_CONFIG` points at the home.

## Joining and leaving a pool

`fact runner join` checks that the API takes the token for the pool's project, and that this machine reaches Temporal
over TLS, before it writes anything. The API does not say which pool of the project a token is for: a token of another
of its pools passes here, and the runner's calls are refused later.

With a person at the terminal, and no `--yes`, it then asks how the machine runs the pool, its slots, which harnesses it
runs and how each signs in (`runner_setup.py`, `runner_sign_in.py`; the prompts are Questionary's, `prompts.py`). Each
secret is written as it is given; the pool and the harnesses (`runner.harnesses`) only at the end, so Ctrl-C joins
nothing.

No harness is ticked on a machine's first `join`; later, those it runs are.

For each harness ticked it asks a subscription or an API key, saying which suits which machine. A sign-in the machine
has is named, and kept unless the person says no. Pi has no subscription: it asks for the model provider, then its key.
The API names no secret a project needs, because a workflow picks its harness from what the machine has.

A session signs in with the subscription when the machine holds both, so a Claude Code API key given in a token's place
ends the token's use: it is removed from `.env`, or, for a key given to one project alone, set empty in the pool's own
file, which leaves the other pools the shared token. For a Codex API key, it offers to remove a login already there, but
never the shared one for a key of one pool alone: `pools/<project>.<pool>/codex/shared-login-unused` then keeps that
pool from it (`fact.core.runner_home.shared_login_unused`), until its own key is removed or replaced by one for every
pool or by an `--env-file` without one. Why not an empty login file: Codex empties its own for a moment as it refreshes
it.

For Claude Code it runs `claude setup-token` in the same terminal, and the person pastes the token. Why not read it from
the command: it draws its own screen, which another program reads badly, on Windows above all.

For a Codex subscription, a ChatGPT plan, it says that the account must allow device code login, then runs `codex login
--device-auth` in the same terminal, installing Codex first when the machine lacks it (`codex_login.py`). The login is
for every project, or for this pool alone.

The installers and the sign-in commands run in the user's home, never the folder the person is in (`harness_setup.py`).
Why: after `su`, the runner's account may not be able to read that folder, and an installer that calls `find` then
fails.

The command runs in a Codex home of its own inside the runner home, removed afterwards, and only `auth.json` is kept.
Why not straight in `codex/`: containers can write that folder, so Codex would read there a configuration an agent left,
on the machine itself. A login that fails also leaves the one before.

It writes the token, then the entry, then installs and starts the user service. A runner already running takes the pool
within seconds, and nothing is installed: `join` waits up to 15 s for the pool to be connected, then shows the status,
or says it is not connected yet and names the service log. With no runner running, it waits up to 180 s when asking,
since a first start installs a version. `--no-service` runs the runner in the foreground.

On Linux, `join`, and `configure` when it asks or is given `--type docker`, take a `docker` pool only on rootless Docker
or Docker Desktop (`runner_docker.py`). On a system daemon, both print the steps that set rootless Docker up and refuse
the pool: when asking, the person checks again, runs without a sandbox or stops there, which leaves the pool's entry as
it was; without questions the command fails. Docker that does not answer is not refused: the pool may be joined, and no
task runs until Docker is there. How Docker runs is read from one `docker info` (`fact.core.machine_docker`), and the
steps are the text files of `core/src/fact/core/rootless_docker/`. The UI's Connect a runner shows the same files:
`web/src/lib/runner-setup.ts` imports them, so the UI's build needs that folder beside `web/` (`docker/api.Dockerfile`).

When that Docker is rootless but cannot apply the CPU, memory or process limit, `join`, `configure` and `status` name
the limit and print the `sudo` commands that give the account's own `user@<uid>.service` the controllers.

`fact runner configure` asks first what to configure, with what is set as the defaults: **All pools**, the default, or
one pool joined. `configure <project>/<pool>` goes straight to that pool.

- **All pools** (`MachineSetup` in `runner_setup.py`) asks the slots, the harnesses and how each signs in, and keeps a
  sign-in for every pool: `.env`, or the runner home's Codex login. A pool's own sign-in stays and still wins for it. A
  machine never asked its harnesses has those it can sign in ticked, for one pool alone too. A harness unticked keeps
  its secrets. Then, for each harness ticked that signs in with a subscription, for every pool or for one alone, it asks
  the [usage reserve](runner-pools.md#the-reserve) of each of its provider's windows, five-hour and weekly for Claude
  Code, those and monthly for Codex, in percent (`runner_reserves.py`), and keeps them as shares in `claude.reserve` and
  `codex.reserve`. `join` does not ask them, and names `configure`. A `FACT_CLAUDE__RESERVE__*` or
  `FACT_CODEX__RESERVE__*` variable, in `.env` too, wins over the file.
- **A pool** (`PoolSetup`) asks how this machine runs it, offers a `local` one the installs it lacks, then says for each
  harness the machine runs where the pool gets its sign-in. The person keeps that, gives one for this pool alone, or
  removes its own to use the shared one again. Claude Code and Pi read the same `ANTHROPIC_API_KEY`, so removing it for
  one removes it for both.

With an option `configure` changes that alone and asks nothing, as does `join` for what its options give. `--slots`
needs no pool. `--type` and `--env-file` change the pool named, else the only one joined, else the one the person picks;
without a terminal the command fails and names the pools.

`fact runner leave` refuses while the pool has runs going on, unless `--force`, because they reach the API with its
token and would fail.

It removes the entry first, then revokes the token, and only then drops its variable. Why the variable last: when the
API does not answer, the token stays in `.env`, where `uninstall` still finds it to revoke. It does not wait for a
running runner, which drops the pool within a second: a revoked token refuses its own pool alone ([pool
tokens](runner-access.md#pool-tokens)).

`leave` keeps the pool's env file and its own Codex login, which a person gave.

`fact runner status` shows the service, the machine's slots, the usage reserves of each harness signed in with a
subscription, how Docker runs when a pool is `docker`, with the steps to take when it is a system daemon or cannot apply
a limit, and how each harness signs in, with the command that fixes a missing one. These are the machine's, so they are
said once. Per pool it shows whether it is connected, [its pause and its runs](#each-pools-pause-and-runs), the secrets
its project's scripts name and the machine lacks, with the files to set them in, and a harness's sign-in only when it
differs from most pools', as with a key of the pool's own. It reads the newest heartbeat on disk the API took, the
advertising generation's, which counts the whole machine, as no API route gives a runner its own connection.

When the API refuses the runner's calls (401 or 403), `status` says so on the pool's line, with the API's reason: the
runner writes it with its heartbeat, or at a start that fails for it.

### Each pool's pause and runs

The pool's line says until when it is paused, in the machine's local time, or that a person must resume it. Under it,
each run on this machine and each run paused in the pool has a line with its task, its short id and its state, such as
`running: Wait for CI` ([the spec](../spec/connecting-a-runner.md#the-state-of-each-run)).

Both come from [the API's answer to the heartbeat](runner-pools.md#what-a-heartbeat-is-answered), which the runner
writes in the heartbeat's file with its time (`answer`). When the last heartbeat got no answer, the pool's line says
that the API does not answer, and the last answer's states follow with their time.

A run the machine holds that the answer does not name shows its id alone, with its state unknown: one claimed since, one
ended whose workspace is going, or every run when the record has no answer, as an older generation's.

## A pool whose token is revoked

A running runner removes a pool once the API names it as revoked in an answer: its runner was removed in the project's
Settings, or the project was deleted (`fact.worker.revoked_pools`). It takes the entry out of `fact.yaml`, then the
token's variable out of `.env`, by the code `leave` uses (`fact.core.runner_home_files`), and logs the pool and why. It
keeps the pool's env file and its own Codex login too. Reading its home again, it then serves the pool no more and goes
on with the others.

All the pools an answer names leave in one edit. When the home cannot be written, the runner stops serving them all the
same, and tries again each time it reads its home.

It removes the pool only while the home holds the token that was refused, so a pool joined again with a new one stays.
Nothing else removes a pool: with the API out of reach, a 5xx, a 403 or a 401 that names no pool, the home stays as it
is.

`fact dev`'s runner removes it from the checkout `fact dev` was started in, which `fact dev` names to it
(`FACT_DEV_CHECKOUT`), and from every pin's copy. A pool given on the command line is in no file: the runner leaves it
out of what it serves.

A runner left with no pool stays up and calls nothing: no heartbeat, no Temporal JWT, no project list. It serves a pool
joined later within seconds. Started again with none, it waits for one too, as long as its home has a `fact.yaml`; `fact
dev` starts its runner only once a pool is joined.

## Setting up `fact dev`'s runner

With `--dev`, `join` and `configure` set up `fact dev`'s own runner. They ask the same questions, the usage reserves
apart, but write to the checkout they run from (`fact.core.dev_home_files`): the pools, slots and harnesses to
`fact.local.yaml`, the tokens and secrets to `.env`. Only the `runner` section of `fact.local.yaml` is written again;
its other lines stay as they are, comments included. Codex's login stays in the runner home's folder, where every runner
of the account reads it.

They differ from the plain commands so:

- the API is the settings' own, and no service is installed or started: `join` waits up to 90 s for the pool to connect,
  as `fact dev` starts its runner for the first one, which takes a minute more without a GitHub App;
- `fact dev` must be running, from this same checkout (its lock file names it), and `FACT_ENV` must be `local`, the only
  one that reads `fact.local.yaml`; otherwise they say so and change nothing. Why the same checkout: each write replaces
  the pins' copies, so another worktree's `.env` would take the place of the factory's;
- a sign-in is for every local project, so `--env-file` is refused and `configure --dev` asks only how a pool runs;
- the usage reserves are neither asked nor shown: its runner reads them from the settings files;
- any Docker is taken, a system daemon on Linux included.
