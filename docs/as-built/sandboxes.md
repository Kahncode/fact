# Sandboxes

How the `docker` runner isolates a run, what its containers mount, and where their images come from. The interface both
runners share, git in a clone and slots are in [runners](runners.md).

## One container per run

A run on a pool that its machine runs `docker` gets one container, `fact-run-<run id>`, and one volume, `fact-ws-<run
id>`, mounted at `/workspace`. Both are labelled with the run.

Each project version has its own `DockerRunner`, with the images of its sandboxes
(`worker/src/fact/worker/runners/docker.py`).

No command of a run touches the host's disk, except a harness that signs in with a [login file](#a-harnesss-login). The
worker drives the container through the `docker` CLI, every repository is cloned inside it at `/workspace/<repository
name>`, and handle paths are container paths.

`prepare` follows the same rules as on `local`: the run lock, `WORKSPACE.md` written last, a finished container
returned, and anything half-made removed and made again. It fails when the image lacks `/usr/bin/git` or `/usr/bin/env`.

`exec` starts a stopped container first, such as after a reboot.

`teardown` removes the container, its cache container and the volume; each may already be gone.

## Hardening

The container starts with these arguments, in this order:

1. fact's hardening: `--cap-drop ALL`, `--security-opt no-new-privileges`, and the pool entry's `--memory` (`8g`),
   `--cpus` (4) and `--pids-limit` (4096).
2. fact's own: its name and label, `--init`, the user `fact`, the mounts and `/workspace` as the working folder.
3. The `run_args` of the runner's pool entry.
4. The `sandbox_args` of the workflow.

fact itself adds no Docker socket, and one bind mount: a harness's login, below.

### A harness's login

When the machine holds a login file for the pool, such as Codex's `codex/auth.json`, the container mounts its folder at
`/opt/fact-runner/logins/<folder>`, writable (`runners/docker_logins.py`). It is the folder and not the file, because a
refresh replaces the file and takes a lock beside it. The pool's own login is mounted instead of the machine's when it
has one.

A container gets the logins there are when it is made. A pool's shared light container is named by them too, so a chat
after a new sign-in gets a new container. A session in a container made before the login ends a runner configuration
error, and goes on in a new one once the pool is resumed.

On rootless Docker the runner's account is the container's root, so the user `fact` cannot read a file that is the
account's alone. Before a session, the runner checks as `fact` that the login can be used. When it cannot, a throwaway
container, with no network and that folder alone, gives the folder and its files to `fact`'s group.

After a refresh in a container the file belongs to `fact`, and the runner's own account cannot read it. A Linux machine
that serves both a `docker` and a `local` pool with Codex therefore needs a login for each. A `local` session that
cannot read the file ends a runner configuration error saying so.

**A run's container, a cache container and a light container never run without their limits** (`docker_cli.docker_run`).
Docker refuses `--cpus` when it lacks the controller, but starts the container without `--memory` or `--pids-limit`,
with a warning. Both fail the step, the second after removing the container, and on Linux the error holds the `sudo`
commands that give the runner's account the controllers.

### A workflow's arguments

A workflow's `sandbox_args` come last, after fact's hardening and the runner's arguments, so each one overrides both.
The runner refuses those that weaken the isolation (`core/src/fact/core/sandbox_args.py`): more rights, the host's
files, the host's or another container's namespaces, published ports, a `--memory`, `--cpus` or `--pids-limit` above the
pool entry's own or unlimited, and what fact sets itself (the name, labels, entrypoint and image). The rest passes, such
as `--env`, `--shm-size`, `--tmpfs` and `--ulimit`.

They are read as Docker's own flag parser reads them: `--flag value`, `--flag=value`, a short flag joined to its value
(`-v/host:/x`) or after a cluster of booleans (`-itv`), and `--net` for `--network`. Anything it cannot read is refused:
an unknown flag, a flag without its value, a size or number it cannot parse, and an argument that is no option, which
Docker would take for the image.

The stock `Standard`, `Chat` and `Report` workflows set `--ulimit core=0`, so a process that crashes leaves no memory
dump in the clone: a dump can be gigabytes and hold tokens from the process's memory. It is their own option, not part
of fact's hardening, so a project's own workflow chooses for itself.

A pool entry's `allow_unsafe_sandbox_args` (off by default) lets its owner allow them all, limits included.

The check runs at three places:

- **Load.** A runner refuses a version whose workflow has a refused argument, as a `project` refusal naming the workflow
  and the argument ([workflow versions](workflow-versions.md)). A `github` pool's version is checked against a default
  entry, as its job runs.
- **Start.** `docker_run_args.run_args` and `light_run_args` check again and raise `RunnerError` before a run's own
  container or a pool's shared light container starts. The cache container takes no workflow argument.
- **Project check.** `fact.sdk.check` reports the same arguments. It knows no runner, so a limit passes there when it is
  bounded.

A GitHub runners job runs its container with fact's default limits.

## Commands and tokens

Each command gets a GitHub token that reads the contents of the run's repositories, as `GITHUB_TOKEN`. The API mints it
for the run and the runner reuses it while fresh. The caller's environment wins: a push brings its own write token, and
then no read token is asked for.

A dry run's commands get no token.

A value reaches `docker exec` as `--env NAME`, read from the client's own environment, and never in the arguments.

Why: `--env NAME=value` would show the token in the host's process list, and `docker run --env` would keep it in the
container's configuration.

The agent's git reads the token through a credential helper in the container user's git config, which holds the helper
and never the token. fact's own git ignores that config and gets the same helper with `-c`.

A command runs under a small `/bin/sh` wrapper that records its process group. When it ends, a second `docker exec`
kills that group, because killing the `docker` client stops nothing inside. This happens on a timeout or a cancellation,
and after a normal exit too, so background children end with their command. A timeout with a grace sends the group
SIGTERM the same way first; the wrapper ignores it and returns the command's own exit.

## Fact's own tools in a container

Two volumes hold what fact runs in every container. They are mounted read-only, so the agent can neither replace nor
change what a later run executes.

Each volume is filled before a container is made, once, under an OS file lock on the host.

### The betterleaks volume

The check before a push runs the pinned Linux betterleaks from `fact-tools-betterleaks-<version>-<platform>`, at
`/opt/fact-runner/tools`, never one of the project's image. An image that ships none therefore still has it
([pushes](pushes.md)).

### The harness volume

`fact-harness` at the factory SHA is installed in `fact-tools-harness-<sha>`, at `/opt/fact-runner/harness`, with the
Python it runs on. It starts in any glibc image, without the network and without the image's own Python.

`fact-sdk` at the same SHA is installed beside it, with `fact-check`, for the chats that change `.fact/` ([built-in
workflows](builtin-workflows.md#facts-tools-in-the-sandbox)). The fill checks both start, so a volume holding only the
harness is filled again.

Why: containers are made fresh, so `uvx` would resolve and build `fact-harness` from git before each run's first turn.
Measured: 7.4 s cold with `uvx`, 0.2 s from the volume. The fill takes about 12 s, once per runner and SHA.

Why not a shared uv cache: `uvx` writes to its cache, so it could not be mounted read-only.

A fill that fails (no network, a SHA not pushed, an image without uv) is logged, and the container is made without the
volume: the agent step then falls back to `uvx`, and a `Script` naming `fact-check` fails, saying so. The failure is
remembered until the worker restarts, so later prepares do not wait for the same fill, which may take up to 15 minutes.

fact's own repository runs the harness of its clone, whatever is mounted ([harnesses](harnesses.md)).

## Images

A sandbox is a folder `.fact/sandboxes/<name>/` with its `Dockerfile`. A workflow names one, else the project's
`default_sandbox` is used, else fact's stock image (`fact.core.sandboxes.chosen_sandbox`). A light workspace naming none
always takes the stock image. The same choice is made where a version loads (`version_checks.sandbox_names`), where a
run's workspace is prepared (`prepare_workspace`) and in a GitHub runners job.

Images are built when a runner loads a version, from that version's own checkout, never by a run. They therefore always
match the workflows loaded.

Only runners build images. A version can thus be made current on one runner while its image does not build on another;
that runner notifies it.

An image is tagged `fact-sandbox/<project>/<name>:<hash>`, the hash covering the folder's file paths and contents, and
carries fact's labels. A tag that exists is not built again, so a rebuild with nothing changed is free. The names are in
`core/src/fact/core/sandboxes.py`, which `fact cleanup` and a runner's own cleanup share: an image no remaining project
version names goes once its version drained ([the factory CLI](factory-cli.md), What a runner removes by itself).

The folders are checked before Docker is asked, so a missing one is refused even without Docker. A folder missing or a
build that fails for its own reasons refuses the version ([workflow versions](workflow-versions.md), Refused versions).
Build output goes to the worker's log. `fact.sdk.check` reports a sandbox a workflow or `default_sandbox` names that has
no `Dockerfile`, so a chat that changes it fails before its PR.

### The stock image

The stock image is built from `core/src/fact/core/stock_sandbox/`, tagged `fact-sandbox/fact-stock/stock:<hash>`, and
shared by every project's runs and chats on a runner. It has Ubuntu 24.04 with `git`, `git-lfs` and `build-essential`,
Python 3.15 and uv, Node 22, the three harnesses' CLIs (Claude Code, Codex and Pi), the user `fact` (uid 1000) and
`/workspace`. It pins no release: each build takes the latest uv (`ghcr.io/astral-sh/uv:latest`), CLIs and Ubuntu
packages (`apt-get upgrade`), and only the major versions of Ubuntu, Node and Python are fixed.

### Images built on it

A project Dockerfile that declares `ARG FACT_STOCK_IMAGE` is built on the stock image: the runner passes the stock
image's tag there (`--build-arg`) and builds the stock image first (`worker/src/fact/worker/sandbox_builds.py`). Its
tag's hash covers the stock folder too, so a change to the stock image's files gives it a new tag and a new build; one
that starts from another image keeps its tag. `fact cleanup` computes the tags with the stock folder of its own checkout
and of each remaining factory pin (`cli/src/fact/cli/sandbox_tags.py`), and keeps each of those stock images.

A GitHub runners job's buildx builder runs in a container of its own and cannot start `FROM` an image of the VM's
Docker. A project image built on the stock image is built there with `docker buildx bake`, the stock image a target of
the same bake file given to it as the named context `fact-stock` (`sandbox_bake.py`).

### What an image must hold

Once a project image is built, one throwaway container of it, as uid 1000 with no network, checks for `git`, `git-lfs`,
the CLIs of the harnesses fact ships that the workflows declare for it (one only a
[chooser](agent-sessions.md#chosen-from-what-the-machine-has) returns is not looked for), the user `fact` and a
`/workspace` it can write (`sandbox_needs.py`). An image lacking any of it is removed and the version refused, as for a
failed build, with one message naming everything missing and recommending the stock image. A harness of the project's
own is its own to install, so its program is not looked for. The build argument and these requirements are declared
once, in `core/src/fact/core/sandbox_contract.py`, which the build, this check and the SDK API snapshot
(`sdk/api-snapshot.json`, `sandbox_contract`) all read: a build argument removed or a requirement added moves fact's
minor before 1.0, a build argument added or a requirement dropped its patch.

### Built again after a week

Every hour the newest generation's runner looks at each image its versions use (`sandbox_refresh.py`). One Docker says
was created a week ago or more (`.Created`) is built again under the same tag without Docker's cache, in the background,
the stock image first and every image built on it right after a new stock image. Runs keep starting on the current image
until the tag moves; a run keeps the image it started with, and the chats' shared container takes the new one when it is
next created.

A build that fails leaves the current image in use, is logged and notifies nobody. When it failed is a file in
`<data_dir>/run/sandbox-builds/failed/`, so the image is tried again a day later, a restart of the runner included, even
when what made it due was a new stock image and neither image is a week old by then. The image a build replaced is named
in `replaced/` there and removed, never by force, once no container uses it. The weekly build runs no requirements
check: its Dockerfile passed it already.

After a load that built an image, and after each check that built one again, the worker prunes Docker's build cache on
rootless Docker alone (`worker/src/fact/worker/build_cache.py`), by the rules of the runner's cleanup pass ([factory
CLI](factory-cli.md#what-a-runner-removes-by-itself)). A prune that fails is logged and never fails the build.

In a GitHub runners job every image comes from GitHub's cache. One whose layers are a week old is built again at once
without the cache, which writes fresh layers there.

## Without Docker

A runner without Docker stays up. It runs `docker info` at its start and every `worker.config_poll_seconds`, when it
serves a `docker` pool (`docker_watch.py`, a loop of its own: a config round can wait an hour for an image build).

`docker info` can answer while no container starts, so the runner also tries one test container (`container_check.py`,
of an image fact built, never pulled):

- at its start;
- as soon as a `docker` command hangs for 60 s or is failed by Docker: a 5xx, no daemon, or `docker run` exiting 125
  (`runners/docker_failures.py`). One that starts means a one-off, and nothing changes;
- before an image build, and after one that fails;
- at each check while the pools are held.

An image removed between the check's list and its `docker run` (`No such image`) says nothing about Docker: the check
tries the next one, and passes when all are gone.

A command that starts a container is given 60 s, one that deletes or fills a volume 300 s. A check in a throwaway
container that does not answer fails the step, and is never read as "the tool is missing".

While either fails, it holds those pools: 0 free slots in its heartbeat, with the reason, and no poll for a run. It
sends one `machine` refusal for itself, however many projects it cannot load.

Once a container starts, it lifts the hold and resolves the refusal, and the next config round loads the projects it
could not load before.

An image build fails for Docker's sake when its own error says so or when no test container starts after it: a `machine`
refusal, tried again each round (`sandbox_builds.py`). Any other failed build is the project's, settled until its next
commit.

## The repository cache

A light workspace is a local clone of the runner's repository cache, made after a fetch. A person waits for it, and
cloning from GitHub at each resume would be too slow.

On `local` the cache is `<data_dir>/repos/cache/<owner>.<repo>.git`. On `docker` it is a volume,
`fact-repos-<project>.<pool>-<hash>`, one per pool and set of repositories, mounted at `/repos`.

Why one volume per set of repositories: a run then cannot read one it has no token for.

Each volume carries the label `fact.repos=true`. `fact cleanup` removes those no container mounts and no open run of
their project can use, and `fact reset` all of them ([factory CLI](factory-cli.md)).

### The repository cache is read-only to sandboxes

Only fact writes the cache, in a step of its own with no agent session. A run's container mounts it read-only.

Why: every light run shares it, so a hook, a remote URL or any config key a sandbox could write there would reach later
runs and their tokens.

A refresh trusts nothing it finds. It deletes the cache's `config` and alternates, empties `hooks/`, runs `git init
--bare` again, sets `origin` from the registered repository, and fetches with hooks off.

Why delete the config: editing known keys one by one would keep any key fact did not list.

On `docker` the refresh runs in a short-lived container, `fact-run-<run id>-cache`: the run's image and hardening and
the runner's `run_args`, but never the workflow's `sandbox_args`. The cache is its only mount, and only its fetch gets
the read token. It is removed once the fetch is done.

Each refresh and each clone of one cache take turns on an OS file lock on the host. A refresh deletes the config that
both read, and the lock has to hold across worker processes and outlive the container.

A cache that a fact before 0.35 filled without file contents is fetched whole again, once, at its next refresh. Until
that fetch succeeded, a file the reset keeps says the contents are missing, so a refresh cut short is made up for by the
next one.

### The clone

The run's clone borrows the cache's objects (`git clone --shared`) and writes nothing there. `origin` points at GitHub,
LFS files stay pointers, and the branch and commit identity are the clone's own, so the session commits and pushes from
it as usual.

Why a clone and not a worktree of the cache: light runs of one project share the cache and the same path in their own
containers. One run's `git worktree prune` deleted the registration of another it could not see, and commits landed on
the wrong branch.

git prunes an unreachable object only after two weeks, far longer than a light workspace lives, so a clone never loses
the objects it borrows.

## Chats share a container

A chat is a run of a light workflow that plans or has an `Interactive` step (`fact.sdk.run_workspace.is_chat`):
planning, a gate's chat and a chat on results. Its workspace is a session folder, and nothing of it stays on disk once
its run ends, a failure included. A checkpoint and the saved session file come first ([interactive
sessions](interactive-sessions.md)).

On `local` the session folder is the run's workspace folder, holding the marker `.fact-session`.

On `docker` it is `/workspace/<run id>` in the pool's shared light container, `fact-light-<project>.<pool>-<hash>`, with
a volume of the same name. It has the same hardening and mounts as a light run's container.

The hash covers the image, the repository cache volume, the harness SHA, the [logins](#a-harnesss-login) mounted and the
workflow's `sandbox_args`, so a session that needs another container gets one. Projects never share a container, as a
pool is its project's.

Every command of the chat runs in its own folder, and a `cwd` outside it is refused.

A chat's `teardown` ends the processes whose working folder is in the session folder, then deletes the folder. The
container stays.

The container starts at the first session's use. Once it holds no session folder and nothing used it for
`interactive.idle_stop` (30 minutes), the runner stops it, looking every minute, and the next session starts it again.
An installed runner removes one idle for 3 days that no run holds ([What a runner removes by
itself](factory-cli.md#what-a-runner-removes-by-itself)). A lock makes the start, the stop and that removal take turns,
so a session prepared meanwhile never loses its container.

Each session's start logs `light_session_ready`, with whether the container was already running and how long the folder
took.

### What a crash leaves

A runner that starts removes the session folders of chats whose run ended, on its disk and in its pools' shared
containers, starting a stopped one to reach it. Their live processes are ended first.

A run counts as open only while a slot file of this machine holds it and Temporal says its workflow runs. A run claims
its slot before it makes its folder and frees it after its teardown, so a live chat is never swept.

`fact cleanup`, and an installed runner once the container is idle for 3 days, removes what is still left ([the factory
CLI](factory-cli.md)).
