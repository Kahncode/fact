# Runners

Where a run's work happens: the interface every runner implements, the shapes a runner may take, and which steps run
where. The container is in [sandboxes](sandboxes.md), the pools in [runner pools](runner-pools.md), the agent programs
in [harnesses](harnesses.md).

A pool's runner decides where a run's sandbox lives, and a harness decides which coding agent runs in it. Both sit
behind small interfaces, so a new one plugs in without touching a workflow.

## The factory orchestrates; runners do the work

The factory side does as little as possible, so the design still holds with thousands of runners.

Runners do everything that touches a workspace: git, agent sessions, check commands, project `Script` steps, transcripts
and the diff's signals for classification.

A project's runner also runs that project's workflow code and control activities, never the factory: [project
isolation](project-isolation.md).

A long wait is never one activity held for the whole wait, so it holds no worker slot. A CI wait is a short check on
each poll with a workflow timer between polls. A review wait, which may last 30 days, is one round per activity attempt
with Temporal's retry timer between rounds, so the run's history does not grow with each poll.

A runner lives on its own infrastructure and reaches the factory only through the API, Temporal's public frontend and
the artifact store.

## The runner interface

A runner has four operations: `prepare(workspace_spec) -> handle`, `exec(handle, argv, cwd, env, timeout, stdin,
merge_stderr) -> stream`, `teardown(handle)` and `capabilities()`.

`argv` is an argument list, never a shell string.

`cwd` is relative to the workspace root and must stay inside it.

`stdin` is written to the command, then closed.

The stream yields output lines, then exactly one exit with the exit code and whether the command timed out. The exit
code is -1 on a timeout. Standard error is merged into standard output unless the caller asks for its lines to be
marked.

`teardown` is safe to call twice.

## The worker never runs where the agent runs

Every pool takes one of two shapes, and the runner interface is the boundary between the worker and the agent.

| Shape | The worker runs on | The agent runs in | Pools |
| --- | --- | --- | --- |
| Host and container | A machine, outside the sandbox | One container per run, through `docker exec` | Your PC, a GitHub Actions VM, any VM or SSH box |
| Remote sandbox | A pool worker outside the factory's processes | A provider's sandbox, through its exec API | Daytona, E2B, Modal |

A pool worker that fact hosts serves one project, holds no fact secret and runs outside the factory's own processes.

An agent beside the worker would share its Temporal access, which covers a whole namespace. A platform where fact's
process is itself the only container, with no exec API and no nested containers (Cloud Run), is therefore not a
candidate.

Why: [The worker never runs where the agent runs](../adr/2026-11-28-the-worker-never-runs-where-the-agent-runs.md).

## The runners

| Runner | Isolation | For |
| --- | --- | --- |
| `docker` | One container per run, the workspace on a Docker volume, no host mount but a [harness's login](sandboxes.md), only the secrets a command needs | Every project; the default |
| `local` | None: a full clone per repository on the machine's disk, run as its user | Repositories the machine's owner trusts, with the agent's permission checks on |
| GitHub runners | A container in an Actions job's own virtual machine | Public projects: [GitHub runners](github-runners.md) |
| Daytona | The provider's sandbox | Many parallel sandboxes, fast starts, long interactive sessions |

### The `local` runner

`local` clones each repository in full from its remote into the run's folder, so two repositories of one run need
distinct names.

A workspace shares no git state with another: its `.git`, hooks and config are its own. Runs of one repository never
step on each other, and setup can install hooks pinned to its own environment.

Commands inherit the worker's environment plus what the caller passes. The machine is trusted, and isolation is the
container runner's job.

`local` refuses an agent that would run with its permission checks off.

On a timeout or a cancel the whole process tree is killed.

A workspace never lies inside the pinned checkouts or the running factory's own checkout: the runner refuses one that
would.

### Remote sandboxes

A Daytona pool creates a sandbox through the provider's API from a prepared image per project, stops it when idle,
resumes it on the next step and deletes it when the run ends.

Its concurrency is the account's sandbox quota, with the pool's own cap below it.

Agent credentials are injected as environment variables per sandbox, and nothing else is.

A remote sandbox hands its commits over as a git bundle in object storage, which the control zone pushes. For a private
repository the control zone prepares the workspace, or hands over a short-lived read-only token.

## Workspaces

Each run works on its task branch: `origin/<branch>` when it exists, else a new branch cut from the default branch. A
task has one active [work run](glossary.md#runs) at a time, so the branch is that run's own. A planning run works on [a
branch of its own](planning-sessions.md#spec-and-backlog-edits-stay-in-the-session-until-its-commit).

Every commit a writing step makes is pushed, so a task's next run resumes from the remote branch, unfinished work
included.

`prepare` writes `WORKSPACE.md` in the workspace root, naming each repository, its folder, role and branch, and sets the
commit author to the GitHub App's bot user.

The factory always commits as `fact[bot]`. The `commit_author_name` and `commit_author_email` settings are only a
fallback for a local factory without the App.

`prepare` returns a workspace that an earlier attempt of the same run finished. It removes a half-made one and starts
over.

Attempts that overlap coordinate through a lock on disk, never in a process, so the rule holds across worker processes.

Run ids, repository names and branch names are validated. Teardown finds the folder from the run id, not from the
handle.

A sandbox is disposable on any runner: a run's state lives in its branches and in object storage, so any sandbox can be
recreated from them. A run waiting on a person keeps no workspace: [runs](runs.md).

## A run sticks to one machine

A workspace is on one machine's disk. Once `prepare` lands on a machine, every later step on that workspace goes to that
machine's own queue until teardown. The workspace handle names the queue.

When a machine disappears, its activities time out and the run ends `needs_human`, its branch keeping what was pushed.
Recovering the workspace on another machine is in the [backlog](backlog.md).

## Execution zones

A run's coding work happens in its sandbox, and trusted steps run in the control zone. Each zone is a Temporal task
queue, so a step reaches its zone by the queue it is sent to.

| Zone | Runs | Holds |
| --- | --- | --- |
| Control | Workflow code, the classification decision, the tracker, GitHub, merges, notifications | Credentials minted for the run by the API, narrowed to the project |
| Run sandbox, one per run | Every agent session, lint and tests, and every git step on the run's clone, the push included | Agent credentials, a read token, and a write token for the push command only |

A project's control zone is its own runner, outside the sandbox, for its own workflows and fact's built-in ones alike.
No control zone holds the GitHub App key.

Agents commit locally and never push. A framework step pushes with a command in the sandbox, and the control zone opens
the PRs from the branch on GitHub, never from the clone.

The push is the same command on every runner: in the run's container on `docker`, on the host on `local`. One code path
serves them all.

Each agent session writes its own commit messages.

A sandbox may have its own task queue, so a run can later open several sandboxes, one per repository or per subtask, and
run them in parallel as child workflows. That changes only the queue a step is sent to, never how a workflow is written.

## Long agent steps

An agent step heartbeats every 30 seconds with its progress, has a timeout of its own from start to end, and kills the
agent process when it is cancelled.
