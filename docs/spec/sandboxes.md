# Sandboxes

The container the `docker` runner gives each run: its image, its limits, what it may reach, and how a workspace of several repositories is laid out. Which steps run in it is in [runners](runners.md); what it protects is in [security](security.md).

## `docker`

The worker stays on the host and drives one container per run through the `docker` CLI. No fact process that holds a credential runs inside, so the sandbox never reaches Temporal, the API or the factory's secrets.

Docker Desktop is a prerequisite on Windows and macOS.

Every step on the workspace runs inside: agent sessions, checks, `Script` steps, the base sync and the push.

Why: [The worker never runs where the agent runs](../adr/2026-11-28-the-worker-never-runs-where-the-agent-runs.md).

### Container

`prepare` creates the run's container, idle under an init process, with the run's own volume at `/workspace`. It clones each repository inside, full history and LFS included.

A command starts the container first when it is stopped, as after a reboot.

Each command runs in its own process group. A timeout or a cancel kills that group with a second `docker exec`, since killing the `docker` client does not stop what runs inside.

`teardown` removes the container and its volume. A run that failed or needs a person keeps both for inspection ([runs](runs.md)), until `fact cleanup` removes those of ended runs.

### Hardening

The container runs a non-root user, drops every capability, sets `no-new-privileges`, and by default is limited to 8 GB of memory, 4 CPUs and 4096 processes.

It gets no Docker socket and no bind mount, so nothing of the host's disk is visible.

The root filesystem stays writable. An agent installs tools into its home (uv, npm, pipx), not with `apt`.

The limits and the extra `docker run` arguments of a machine are its owner's settings, per pool: [runner pools](runner-pools.md). An owner may loosen any of fact's defaults on their own machine.

### What a workflow may change

A workflow chooses its image and may add its own `docker run` arguments.

Arguments apply in order: fact's, then the runner's, then the workflow's, so the most specific wins.

The runner refuses a workflow's arguments that weaken the isolation, unless its owner allows it with a setting of that pool. Everything else passes.

Refused, in every spelling Docker accepts:

- more rights: `--privileged`, `--cap-add`, `--security-opt`, `--device` and its variants, `--gpus`, `--user`, `--group-add`, `--runtime`;
- the host's files: `--volume`, `--mount`, `--volumes-from`, `--env-file`, `--label-file`, `--cidfile`;
- the host's or another container's namespaces and cgroups: `--network`, `--pid`, `--ipc`, `--uts`, `--userns`, `--cgroupns` and `--cgroup-parent`;
- ports published on the host, and limits above the runner's own (`--memory`, `--cpus`, `--pids-limit`);
- what fact itself sets to manage the container: its name, labels, entrypoint and image.

A version with such an argument is refused when it loads, naming the workflow and the argument. The project check reports it too.

A list of refusals, not of permitted arguments, so a project can tune its container freely. Its cost is that a new dangerous Docker option passes until it is added to the list.

A machine's risk and resources are its owner's, so a project's config cannot by itself open another person's machine.

### Git in the sandbox

Git runs as in any clone, so the repository's `pre-commit` hooks run at each commit of an agent.

The push sends the branch's LFS objects first, then pushes with `--no-verify`, so the repository's pre-push hooks never run. A project's checks belong in `pre-commit` hooks or check steps.

Tokens reach one command at a time: [secrets](secrets.md).

### fact's own commands in the sandbox cannot be taken over

The agent controls its container. It can put a program named `git` early on `PATH`, change its user's git config, or change a clone's hooks.

Every command fact runs there itself (the push, the base sync, the checkpoint, reading the PR template) calls git by its absolute path, with the user's and system git config and the hooks turned off for that command, and the credential passed to it alone.

The write token is revoked through GitHub's API as soon as the push ends, so a token caught in the container is worth nothing afterwards.

What fact decides from a change (the files it touches, the planning paths, classification's path signals) is read from GitHub, never from the clone.

### Network

A project's containers use Docker's default bridge, with open egress: [security](security.md).

### The inference proxy

On the factory's own pools, an agent's sandbox never holds the harness's credential, and it reaches nothing but the inference proxy.

Why: onboarding's agent reads a repository nobody has vouched for, with a credential the factory pays for. A steered agent must find no key to steal and no machine to attack.

A runner always runs a `_factory` pool this way, as `docker`, and never any other pool. Nothing turns it on or off, so it cannot be left off by mistake. Every other project, fact's own included, brings its own compute and its own key, and its sandboxes stay as they are.

The runner starts the proxy, a container that runs only fact's code. It alone gets the real credential, in its environment.

**Network.** Each of these sandboxes is on a Docker network of its own, shared with the proxy alone. It has no route to the internet, the host, the local network or another sandbox. The network is `internal` with Docker's `isolated` gateway mode, because a plain `internal` network still reaches services on the host. That needs Docker 28. A runner with an older Docker refuses the pool and says so, as when Docker is down.

**Inference.** The sandbox gets an *inference token* where the credential would be, and the proxy's address as the model's. The proxy replaces that token with the real credential and passes the request to the provider otherwise unchanged. It intercepts no TLS.

An inference token is made for one run and works only on that runner, while the run is active there. It is worth nothing to anyone else, and it is scrubbed like any secret a run holds. It tells the proxy which run is asking, so that one run cannot use another's limit.

**Everything else.** The proxy is also the sandbox's only way out. It opens connections to fact's own allowlist: GitHub and the package registries. It refuses every other host, and any name that resolves to a private, loopback or link-local address. A project cannot extend the list.

fact's own commands that run no agent, such as filling the repository cache, use containers outside this network.

Options that were rejected:

- The proxy inside the sandbox: the agent could read its memory, environment and files.
- The proxy inside the runner's process: the sandbox would need a route to the host.
- One address with no token: every sandbox on the machine, ended runs included, would get inference.

### The run token limit

A run on a factory pool may use at most so many model tokens, the *run token limit*. It is one setting of the runner, `max_tokens_per_run`, 2,000,000 by default.

The proxy counts input, output and cache-write tokens as the provider reports them, over all of a run's sessions. Cache reads are not counted, since they cost little and grow with every turn.

At the limit the proxy refuses the run's next request. The step ends `stopped_by_monitor` and the run ends `stopped`, saying that it reached its token limit. Nothing is retried and no gate opens: nobody is there to fix it, and a person may start the task again with a fresh limit.

A request already under way finishes, so a run can go over by what that request uses.

This is not a project's [daily budget](runner-pools.md#budgets), which holds runs and never stops one. A budget protects an owner from their own spending. This limit protects the factory from a run it pays for and a stranger's repository steers.

## Sandbox images

A workflow class names its sandbox, else the project's `default_sandbox` applies, else fact's [stock image](#the-stock-image). A sandbox of the project's own is `.fact/sandboxes/<name>/Dockerfile` in its home repository.

A runner builds the images when it loads a project version, from the pinned home checkout its workflows load from. It builds one image per distinct folder, tags it with the folder's hash, labels it as fact's and reuses it while the hash is unchanged.

The control worker never builds one, so it needs no Docker.

A version whose image fails to build is refused, so it never becomes current.

A run is given its image's tag and never builds or picks its own. A PR that edits a Dockerfile takes effect once it is merged and loaded.

### The stock image

fact ships one image, the *stock image*. Every project's runs use it unless the project names a sandbox, and so do chats and onboarding. A new project therefore runs with no Dockerfile to write.

It holds what fact needs in a sandbox, and what most repositories need to install their packages:

- Ubuntu with `git`, `git-lfs` and a compiler toolchain (`build-essential`);
- uv, Python and Node;
- the CLI of every harness fact ships;
- the user `fact` (uid 1000) and a `/workspace` it can write.

Databases, browsers and other languages stay out. A project that needs one has an image of its own.

One image rather than a light one for chats and a fuller one for runs: the two would hold nearly the same things, and a runner builds and stores one.

Each runner builds the stock image from fact's own files. It is published nowhere until a project's CI has to build on it ([Sandbox registry](#sandbox-registry)).

### A project's own image

A project's Dockerfile starts from the stock image and adds only what is missing. The runner passes it the stock image of its own fact version:

```dockerfile
ARG FACT_STOCK_IMAGE
FROM ${FACT_STOCK_IMAGE}
USER root
RUN apt-get update && apt-get install --yes postgresql
USER fact
```

A project image built on the stock image is built again when the stock image changes.

Why: a Dockerfile written from nothing copies fact's own needs, then falls behind when they change.

Extending it is recommended, in the docs and in what fact's agents write, and never required. A project may start from any image that has what fact needs: `git`, `git-lfs`, its harness's CLI on `PATH`, the user `fact` (uid 1000) and a `/workspace` it can write.

A runner checks each image for these once it is built. One that lacks something is refused as a build that fails is, with a message that names everything missing and how to add it, the stock image first. Why: the same gap found by a run would fail in the middle of a task, with an error about something else.

### Versions in the stock image

The stock image pins no release. Each build takes the latest harness CLIs, uv and Ubuntu packages. Why: the CLIs release every few days, and a pin would be one more thing for a person to move each time. The cost is that two runners may hold different versions.

Only the major versions of Ubuntu, Node and Python are fixed, and each build takes their latest patches. A new major can break a project that changed nothing, so fact moves it on purpose.

fact does not test a new CLI before using it: it trusts its makers to release a stable one.

### When an image is built again

A runner builds an image again when its folder changes, when the stock image it is built on changes, and when it is a week old.

Why the week: an unchanged Dockerfile is never built again by itself, so "latest" would stay the latest of the day the runner first built it. Not at each upgrade of fact: several in one day would each cost every runner a build, and a month without one would bring nothing new. The week is fixed, with no setting.

The weekly build ignores Docker's cache, and goes on in the background while runs start on the current image. A run keeps the image it started with. The chats' shared container takes the new one the next time it is created.

When it fails, the current image stays in use and the runner tries again the next day. This is logged and notifies nobody, since nothing waits on it.

The image it replaces is removed once no container uses it.

### Sandbox registry

A project may name a container registry, `sandbox_registry: ghcr.io/<owner>` in `.fact/project.yaml`. GitHub's registry comes first, any other later.

With a registry, the project's own CI builds each image once, with a GitHub Actions workflow fact provides, on each push to the default branch that changes `.fact/sandboxes/`. A Dockerfile is project code, so it then builds on GitHub's machines, never on the control plane or a runner.

A project version becomes current only once every image it names exists in the registry. The check is a manifest lookup and needs no Docker.

Runners pull with a credential from the API, granted for an active run of their pool and narrowed to the project's images, and never push.

Tags that no pinned version names are pruned.

Images are `linux/amd64` until a runner of another architecture joins.

Without a registry each runner builds the images itself. That suits a pool on one machine and offline development. A version whose image does not build is then refused only by the runner that tried, which notifies, and runs pinned to that version wait until a fixed version is current.

## Refused versions

A worker that cannot load a project version refuses it and keeps serving every other one. The refusal's class says where it is fixed: [project problems](project-problems.md).

Whatever a commit settles is settled once per home commit: a failed check, an invalid `.fact/project.yaml`, a missing `.fact/`, a sandbox without its folder, a `fact` range, a pool. It is notified at once and not tried again before the next commit.

A sandbox that fails to build is settled per commit on the runner that built it, never rebuilt every round.

A machine's failure (Docker, the network, the file system) is tried again each config round, and notified once the same commit has failed 3 rounds in a row.

A runner that finds Docker unavailable, at start or later, does not exit. It stays connected, advertises no free slot with the reason in its heartbeat, sends one `machine` refusal for itself, checks Docker again each round, and resolves the refusal once Docker answers.

## The repository cache is read-only to sandboxes

A light workspace (planning, onboarding, AI edit) clones each repository from the runner's repository cache, sharing its objects, so a session starts in seconds.

The cache is one volume per pool and repository set. It is mounted read-only in every sandbox.

Only fact writes the cache, in a step of its own with no agent: it fetches with that run's read token, setting the remote URL, the refspec and the config again and emptying the hooks each time.

Each run's own clone is writable, in its own volume, and sessions commit and push from it. Nothing one sandbox writes reaches another run, so a steered agent cannot plant a hook or a remote for the next one.

A light workspace is a clone, not a git worktree: runs sharing a cache would take over each other's worktree registrations.

### Chats of one pool share a container

A project's chats (planning, AI edit) on a `docker` pool share one long-lived container per pool, each session in a folder of its own: [planning sessions](planning-sessions.md).

This is the one exception to sandboxes sharing nothing writable. Projects never share a container.

## How multi-repo works

A project's config lists its repositories. A run clones each one it needs side by side, so one agent sees the backend and the mobile app together.

`WORKSPACE.md` at the workspace root describes the repositories and how they relate. Every prompt names it by its path.

An agent session starts in the clone when the workspace holds one repository, and at the workspace root when it holds several: [harnesses](harnesses.md).

A run opens one PR per repository it changed, links them to each other in their descriptions, and records a merge order, such as backend before mobile, that the UI shows: [change sets](change-sets.md).

## Testing the sandbox

Tests against a real Docker skip on a machine without it. CI on Linux always runs them.
