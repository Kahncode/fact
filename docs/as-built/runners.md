# Runners

How a runner gives a run its workspace: the `Runner` interface, the `local` runner, which machine a run sticks to, how
many workspaces a machine holds, and how git runs in a clone. The `docker` runner is in [sandboxes](sandboxes.md), and
the process around it in [workers](workers.md).

## The interface

A `Runner` (`worker/src/fact/worker/runners/base.py`) prepares a workspace, runs commands in it and tears it down. There
are two: `LocalRunner`, on the host with no isolation, and `DockerRunner`, in a container.

`prepare` makes one checkout per repository on its task branch and returns a handle: the workspace's folder, each
clone's path and branch, and the queue of the machine that holds it. On `docker` the paths are the container's.

`exec` runs an argument list, never a shell string, and streams its output lines, then one exit. The exit code is -1
when the command timed out. With a `grace`, a command at its timeout is asked to stop first and killed only once the
grace is over; its output until then is kept. `cwd` is refused outside the workspace.

`teardown` removes the workspace and may be called twice. It derives the folder from the run id, not from the handle, so
a handle can never point it elsewhere.

A runner also says how fact runs its own git, shell and betterleaks in its workspaces, and where `fact-harness` is
installed.

Which runner serves a pool is the runner machine's choice, made by its `runner.pools` entry ([workers](workers.md),
Pools and settings read again). A version on a `local` entry builds no sandbox image.

An installed runner on Linux gets a `docker` pool only on rootless Docker or Docker Desktop: `fact runner join` and
`configure` check it ([setting up a runner](runner-setup.md#joining-and-leaving-a-pool)). With `--dev`, for `fact dev`'s
runner, they take any. The runner itself takes any Docker, but never runs a task's container without its limits
([sandboxes](sandboxes.md#hardening)).

## The local runner

The `local` runner clones each repository in full into `<workspaces_dir>/<run id>/<repository name>`, LFS files
included. Repository names in one run must therefore be distinct. Run ids, repository names and branch names are
validated.

Why a full clone and not worktrees of one mirror: worktrees share the mirror's `hooks/`, and `pre-commit install` pins
the newest workspace's environment, so two runs of one repository broke each other's commits. A clone takes seconds,
little next to a run.

The task branch is checked out from `origin/<branch>` when it exists, else from `origin/<default branch>`. A task has
one active work run at a time, and a planning run has a branch of its own, so the branch is always the task's own.

Whether it exists is asked with `git rev-parse --verify --quiet refs/remotes/origin/<branch>` (`repo_cache.pushed`,
which both runners use, for a full clone and for a clone of the cache). Git exits 1 for a new task's branch, which is
its answer and is logged nowhere. The answer counts only when the command printed nothing: any other exit code, or the
same code 1 with output (a broken ref's warning, `docker exec` on a container that is gone), fails `prepare` with the
command's output, since starting from the default branch would then lose the earlier work.

git LFS must be installed on the host: `prepare` fails with an install hint without it.

Commits are made as the GitHub App's bot user (`fact[bot]`), whose name comes from the API. Without the App, or when the
lookup fails, they are made as `commit_author_name` and `commit_author_email`.

`prepare` refuses a workspace inside `pinned_dir` or inside the checkout of the running factory, so an agent never edits
the code it runs on.

Clones use the host's git credentials. The push gets its own write token ([pushes](pushes.md)).

### Commands on the host

A command inherits the worker's environment, plus what the caller passes. Nothing is sandboxed.

Why: the machine is trusted, and isolation is the container runner's job. Hardening the local runner only broke normal
tools: without `PATHEXT`, for example, pre-commit could not find `git.exe`.

A command runs in a process group of its own, with stderr merged and standard input closed unless the caller asks
otherwise. On a timeout or a cancellation its whole process tree is killed. On Windows a descendant of a leader that
already died cannot be reached.

On Windows the program is looked up in the `PATH` of the command's own environment, never in the worker's folder, so a
`.cmd` shim such as `pnpm` starts. A name found nowhere is passed on unchanged, so the error names it; a shell step then
exits 127.

A `.cmd` or `.bat` given an argument with a character cmd.exe interprets (`"&|<>^%!` or a line break) is refused, not
escaped.

## Preparing and tearing down

`prepare` and `teardown` of one run take turns on an OS file lock, `<workspaces_dir>/.<run id>.lock`. The runner keeps
no lock and no registry in memory.

Why a file lock: it holds across worker processes and is released when its process dies. An in-memory lock would be lost
at a restart, and a retry on another worker could then delete a live workspace.

`WORKSPACE.md` lists the workspace's repositories, folders, roles and branches. It is written last and renamed into
place, so it marks a finished workspace.

`prepare` returns the workspace an earlier attempt of the run finished, reading its branches back from git. Otherwise it
removes any half-made one and starts over. A retry therefore never removes a workspace another attempt returned.

`prepare_workspace` heartbeats and is awaited until a cancelled attempt has stopped, so a retry starts only once the
stale attempt is cancelled or its worker is gone.

After the checkout, `prepare_workspace` names in the handle each repository whose branch lacks the base's head. The
workflow merges the base into those once the workspace is set up ([change sets](change-sets.md)). Only a resumed branch
can be behind, and a check that fails counts as behind.

The workspace is then set up with each repository's `setup` commands from `.fact/repo.yaml`, as steps in the sandbox
([run lifecycle](run-lifecycle.md), The default workspace).

Why in the sandbox: setup runs the repository's own code. It also installs the git hooks, so the agent's commits run
them.

A run that ends with its work done and pushed is torn down, and so is a stopped one. Any other end (`failed`,
`needs_human`) leaves the workspace on disk, unless a long wait already removed it, and the runner's own cleanup or
`fact cleanup` removes it later ([What a runner removes by itself](factory-cli.md#what-a-runner-removes-by-itself)).
Chats are always torn down ([sandboxes](sandboxes.md)). Long waits are in [run lifecycle](run-lifecycle.md).

A workspace left behind holds only what was never committed: each step that writes pushes its commits. The task's next
run clones afresh from the remote branch. No sweep removes such workspaces by itself, because one raced new prepares.

A teardown ends a live agent session's process first, then deletes the folder in a thread, as a large tree can take
minutes.

## Light and dry workspaces

A light workspace (a workflow's `light_workspace`: planning, a gate's chat, a chat on results) clones the runner's
repository cache instead of GitHub, as a person waits for it ([sandboxes](sandboxes.md), The repository cache).

A dry workspace holds only what the run's base commit reaches, with no remote ([experiments and
benchmarks](experiments-and-benchmarks.md)).

## A run sticks to its machine

While a run has no handle, its `prepare_workspace` goes to the pool's queue `runner-<project>.<pool>`. The handle names
the queue of the machine that prepared it, `runner-<project>.<pool>-<machine id>`, and every later workspace activity
goes there until teardown.

Why: a workspace lives on one disk, so its run cannot change machines while it has one.

A second `prepare_workspace` of the same run goes to the same machine too. After a long wait tore the workspace down,
the next one may go to any runner of the pool.

The machine id is `--machine-id`, by default the host name, lowercased to letters, digits and dashes.

The pool comes from the run's input, because the workflow sandbox cannot read the version's config.

## Slots on the machine

A runner holds at most its machine's slots at once, whatever pools the workspaces are of: `--slots`, else
`runner.slots`, else 1. `MachineSlots` (`worker/src/fact/worker/machine_slots.py`) is that number and the order the
pools get a free one; each pool's `Slots` records the workspaces it holds.

A runner polls its pools' queues only while a slot is free, one poll at a time for each worker of a queue. A poll holds
no slot: it may wait a minute on a pool with no work, which would keep the slot from a pool that has some.

When a slot frees up, the pool with the fewest workspaces on the machine polls first, then the one given a slot longest
ago. Each next pool polls once the ones before it have had a poll out for a second.

Why a second is enough: Temporal answers a poll at once when its queue has a task, so a fairer pool with work has taken
the slot by then. An idle pool costs the others that second, never a slot.

A task a poll got counts as a slot taken until `prepare_workspace` claims it, before it prepares anything; the teardown
frees it. Two polls answered at the same moment for the last slot leave one claim refused, retryably
(`RunnerSlotsFull`), and Temporal hands the task on. A task on its last attempts takes a slot past the size instead, so
refusals alone never fail a run.

The factory starts runs per pool, each within the free slots the runner advertises, so two projects' pools may both be
given the last one. The second run waits in Temporal for the next.

The prepare of a light workspace comes on the pool's past-cap queue, polled whatever the slots, and holds one past the
runner's size. A chat therefore starts while the machine is full.

Held slots are on disk, in `<data_dir>/run/slots/<generation>-<project>.<pool>.json`, so a restarted runner still counts
the workspaces it holds.

A run that ended without a teardown keeps its files but not its slot: the runner asks Temporal which held runs are
closed and frees theirs, every 30 s. Why also with slots free: during an upgrade the slot counts as taken for the
machine's other generations, and the runner's cleanup keeps the sandbox of a run that holds a slot ([What a runner
removes by itself](factory-cli.md#what-a-runner-removes-by-itself)).

Each generation's runner has the whole number of slots, so during an upgrade a machine may hold more workspaces than its
slots.

### What the runner advertises

Every 30 s, and after each agent step, a runner sends a heartbeat: its machine id, and per pool how it runs it, the
machine's slots, the free ones, whether other pools share them (never which), the ids of the pool's runs holding them,
its fact version and how each harness the machine runs signs in for the pool (`harness_sign_ins`: `subscription`, `api
key` or `missing`, never a value), and the names of the secrets the harness values of the project's versions running
here need and the machine lacks (`secrets_missing`).

The harnesses are `runner.harnesses` of its `fact.yaml` (`fact.local.yaml` under `fact dev`), the ones ticked in `fact
runner join`. A machine never asked (joined with `--yes`) names each harness fact ships that it can sign in, and none as
missing. The sign-in is the one a session would use, the subscription first (`fact.worker.secrets.sign_ins_held`), so a
pool with secrets of its own may differ from the others.

A pool on hold advertises no free slot, with the reason. Its slots then poll for no run, past-cap claims included.

The heartbeat carries no usage. A runner whose Claude or Codex account reaches its reserve pauses its pools instead
([usage watch](runner-pools.md#usage-watch)).

Each heartbeat is also written to `<data_dir>/run/heartbeats/<generation>.json`, which `fact runner status` reads, with
whether the API took it and, on a 401 or 403, why it refused it (`refused`), and with what the API last answered of the
pools' pauses and runs (`answer`, kept while the API does not answer). A runner left with no pool sends no heartbeat and
removes the file. That file alone also names, per pool, the secrets the `Script` steps of the project's versions running
here need and the machine lacks (`script_secrets_missing`, `VersionWorkers.scripts_missing`), read at each heartbeat.
Only the generation advertising the machine writes one ([runner pools](runner-pools.md#capacity)).

## Git in a clone

Every step that runs git in a run's clone is a workspace activity and runs it through `Runner.exec`, with one code path
for both runners (`worker/src/fact/worker/workspace_git.py`). No control activity opens a path of the workspace.

fact's own git commands cannot be taken over by the agent working in the clone, which can edit its `.git/config` and put
its own programs on `PATH`.

- git is started by its absolute path, never looked up on `PATH` at the call.
- Settings passed with `-c` win over the clone's: no hooks, no fsmonitor command, no `ext::` transport, and git's own
  `ssh`, `receive-pack` and `upload-pack`.
- On `docker`, the agent user's and the system's git config are off, and `PATH` is limited to root-owned folders.
- On `local`, your own git config is kept, since a fetch needs its credentials and the agent already runs as you.

The shell fact starts to read and write files in a container is `/bin/sh` by its absolute path, for the same reason. On
`local`, fact reads and writes files directly.
