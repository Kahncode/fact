# Workers

How fact's Temporal workers are split into processes, which queue each activity runs on, and which credentials it uses.
How a project version is loaded is in [workflow versions](workflow-versions.md), where a workspace lives is in
[runners](runners.md).

## The runner

The worker package runs as one of two roles, each its own process: `python -m fact.worker --role runner` (what `fact
runner` starts) and `--role github-job` ([GitHub runners](github-runners.md)). `--role` is required.

The control plane does no compute and runs no Temporal worker: the API and the foreman only start, signal and read
workflows. Every workflow, control activity and workspace runs on a runner of its project. A worker for fact's own work,
with the factory's credentials, does not exist: a scheduled task's fire and the restarts after an upgrade are done by
the project's runner, through the API.

Why: [Project code never runs in the factory](../adr/2026-12-04-project-code-never-runs-in-the-factory.md) and [The
worker never runs where the agent runs](../adr/2026-11-28-the-worker-never-runs-where-the-agent-runs.md).

### What it serves

A runner (`worker/src/fact/worker/runner_role.py`) serves one or more pools, each keyed `<project>/<pool>`, and hosts
the projects of those pools. For each project it runs the version's workflows on `wf-<project>`, fact's [built-in
workflows](builtin-workflows.md) and `fire_schedule` ([internal tasks](internal-tasks.md#firing)) on `builtin-<project>`
(a deployment of their own, from the first time the project's `.fact/project.yaml` reads, on each of the project's pools
it serves), and its control activities on `control`, in the project's namespace.

A runner hosts a project whichever of the project's pools it serves. A run on a `github` pool is therefore hosted by a
long-lived runner of another pool.

Several runners of one project all poll its queues, and Temporal gives each task to one of them. A project's tasks wait,
"none connected", while no long-lived runner of its pools is connected, a `github` pool's included ([runner
pools](runner-pools.md)).

A runner runs the workspace activities of each version on every pool of its project it serves, one set of workers per
pool, builds their sandbox images ([sandboxes](sandboxes.md)), and follows their `.fact/` changes. The newest
generation's runner makes its projects' versions current and records them in the generation. On Windows a runner also
keeps its machine awake while its projects have runs ([runner pools](runner-pools.md), Keep awake).

A runner holds no GitHub App key and no service token. It refuses to start while its settings or environment carry
either. The key's path read from a checkout's `.env` is dropped from its settings instead, and `fact dev` starts its
runner without those variables.

Why: a project's workflow code runs in the process that imports it, so that process must hold no factory credential. The
runner already loaded every version of its pools for their workspace steps.

Every call a runner makes to the API goes to a `runner` route with its pools' tokens and its machine id, never the
factory's own credential. Every GitHub token its commands need, and the identity its clones commit as, comes from the
API for the run ([runner credentials](runner-access.md)).

At start a runner asks the API for the App's identity. A 503 means the API has no GitHub App: the runner then runs its
commands and pushes without tokens, which is what a local factory on bare remotes needs. Any other failure keeps asking
for tokens later.

A token the API refuses with 403 or 409 (another project's run, a repository outside the project, an ended run) fails
the activity for good: it is the API's final answer for that run, and a retry would only delay the failure.

### Pools and settings read again

A runner serves exactly the pools of its `runner.pools` settings and its `--pool` options, and reads nothing of a pool
from the factory but that its token is revoked, which [removes the pool](runner-setup.md#a-pool-whose-token-is-revoked).
With none it waits for one to be joined when its runner home has a `fact.yaml`, and otherwise says so and exits. It
never serves a `github` pool.

A pool with a `runner.pools` entry runs as the entry says: `type` `docker` (the default) or `local`, and for `docker`
the limits `memory`, `cpus`, `pids`, `run_args` and `allow_unsafe_sandbox_args` (a workflow's `sandbox_args` that weaken
the isolation pass, [sandboxes](sandboxes.md)). A `local` entry that sets one of these limits is refused. A bare
`--pool` runs `docker` with fact's default limits.

A runner reads its settings again within a second of a change to its home's files (and every minute whatever their times
say), and wakes its heartbeat, and its config round for a pool added, so a pool joined is advertised and loaded at once,
and the versions already running start their workers on it in the same round (`worker/src/fact/worker/joined_pools.py`);
no change needs a restart, and one made while the runner still loads its first projects is read once they are loaded
([the runner home](runner-setup.md#the-runner-home)). Settings that do not read change nothing.

New slots, sandbox limits and [usage reserves](runner-pools.md#the-reserve) apply at once, the limits to the containers
started from then on.

A pool whose `type` changed takes no new run until its runs on the machine have ended, then runs the new way at the next
config round (`pool_switch.py`). A pool going from `local` to `docker` first gets the sandbox images of the versions
served; while they do not build, the pool stays on hold and says why. No worker is stopped: the runner a version's
activities hold follows the pool's entry (`PoolRunner`).

A pool added gets its token on every call at once, a fresh Temporal JWT is asked for, and its project is loaded in a
config round run at once, which the read wakes (`wake.Wake`).

A pool removed leaves the heartbeat and the pools new versions serve, its token is no longer sent, and its slots are
held so its workers poll no new run. Joined again, it takes the same slots back.

Why: holding the slots reuses what happens when Docker is down, so no worker has to be stopped or rebuilt.

### Connection and namespaces

Each project's workers run in its own Temporal namespace, `fact-<project>`, `fire_schedule` included.
`temporal.namespace` is only the one a process connects with; nothing runs there.

A process connects to Temporal once and takes a client per namespace from that connection, so one refresh of its JWT
reaches every namespace.

A process connected without a JWT registers a project's namespace, with the factory's retention, before it serves it. A
runner connected with a JWT cannot: the API registers the missing ones at its start and when it issues the JWT ([runner
access](runner-access.md)).

A runner that starts while a project's namespace is missing refuses that project, tries it again each config round, and
serves the others.

Each project's workers run in an asyncio task of their own (`version_stacks.py`), and the next config round starts again
those that ended. Why: the SDK cancels the task that started a worker when the worker fails for good, which ended the
whole runner, and every project on it, for one project's missing namespace.

With `temporal.jwt` on, a runner asks the API for its JWT and replaces it once two thirds of its life has passed. A
failed refresh is tried again every 5 s. With `temporal.tls` it connects over TLS, trusting only `temporal.ca_cert` when
set and checking against `temporal.server_name`.

## Queues

| Queue | What runs there | Who polls it |
| --- | --- | --- |
| `wf-<project>` | The project's workflows and its `fact.hook` and `fact.prepare_session` workflows | Its runners |
| `builtin-<project>` | fact's [built-in workflows](builtin-workflows.md) served for the project, `fire_schedule`, and the same two framework workflows | Its runners |
| `control` | Control activities, per namespace | The same runners |
| `runner-<project>.<pool>` | `prepare_workspace` | Every runner of the pool with a free slot |
| `past-cap-<project>.<pool>` | `prepare_workspace` of a light workspace | Every runner of the pool, whatever its slots |
| `runner-<project>.<pool>-<machine id>` | Every workspace activity | That machine alone |
| `runner-github-<run id>` | Every workspace activity of one run | That run's GitHub runners job |

Every activity has an `ActivitySpec` (`core/src/fact/core/activity_specs.py`): its zone (`control` or `workspace`),
longest duration, retries, cancellation and whether it has an effect outside its run. The zone decides the queue. A
worker refuses to register an activity with no spec.

Each project version has its own set of activity workers, registered under the version's deployment and build id. A run
pinned to a version therefore runs its activities on workers of the same build as its workflow.

Why: Temporal sends a pinned workflow's activities to the pinned version only when their queue belongs to that version.
A queue outside it makes them independent activities, run by whichever version is current there.

One queue can belong to several projects' deployments at once. The SDK refuses two workers of one process on the same
queue and build id, which is why two projects never share one ([workflow versions](workflow-versions.md)).

The queues route work and cap nothing. How many runs go at once is up to the free slots the pool's runners advertise and
its `max_concurrent_runs`, if it has one, which the API enforces; how many workspaces a machine holds is its slots
([runners](runners.md)).

Workflow code calls activities by name, and neither `fact.sdk` nor a workflow imports the worker. Why: [The activity
contract is by name](../adr/2026-11-25-activity-contract-by-name.md).

No activity, harness or helper reads a run's experiments: workflow code reads them and passes what a step needs.

## Heartbeats and waits

The worker heartbeats every activity every 30 s while it runs; an activity never heartbeats itself. The heartbeat
timeout is 2 minutes, so an attempt whose worker is gone ends then and not after its whole duration.

Why: a heartbeat loop copied into each activity is the one the next activity forgets.

An activity hands the progress it wants kept to `heartbeats.report`. Each beat carries the last details reported, and
until an attempt reports, the previous attempt's, so a retry keeps what the earlier one knew. The agent step reports its
turn count, session id and phase, and a phase change is sent at once.

An activity that writes in a workspace for long (`agent_step`, `shell_step`, `script_step`, `sync_base`, the pushes,
`prepare_workspace`) is awaited until its cancellation has completed (`cancellation="wait"`). Control activities are
short and own no sandbox, so they need no such wait.

Why: with Temporal's default the workflow would see the cancellation at once and tear the workspace down while the agent
still writes in it.

Waits on CI and on reviews hold no worker slot: their activities run no longer than one poll, and the wait between two
polls is a timer or a retry.

`wait_for_ci` is one poll per activity with a 30 s workflow timer between polls, at most an hour, so its history stays
small. `wait_for_review`, up to 30 days, is one round per attempt, 60 s apart by Temporal's retry timer.

`wait_for_answer` is the one exception: a single activity stays open and reads the issue every 60 s ([agent
sessions](agent-sessions.md), Asking a person).

Why: a workflow timer per poll would pass Temporal's 51,200-event limit within days, while retries do not grow the
history.

A webhook wake ends a wait's sleep early and never changes these intervals. What polls share between activities (ETags,
permission lookups) is a process-local cache, and losing it costs only speed.

## Refused calls

A call whose retry would fail the same way fails its activity at once; the rest is left to the retry policy, or skipped
by a poll. There is one rule for each side:

- **The factory API** (`worker/src/fact/worker/factory_api.py`): every 4xx but a 429 is final, 408 included, which the
  API gives to no worker's call. A 429 is retried: Cloudflare, in front of the hosted API, limits the requests of one
  address on `/api/v1/projects/*`, on paths containing `/stages/` and on `/api/v1/stream` (past 200 in 10 seconds, it
  answers 429 for 10 seconds), so another process on a runner's address can get a runner's call refused. The activities
  calling those paths (`read_open_tasks`, `read_started_tasks`, `apply_proposal`) retry for longer than the block. A 5xx
  or a network error is retried too. A status with its own meaning is read first, such as the 404 of an internal task
  whose row is gone.
- **GitHub** (`worker/src/fact/worker/github_errors.py`): 400, 401, 403, 404, 410 and 422 are final. A 403 that is a
  rate limit (`GitHubError.rate_limited`), a 429, any other status and a 5xx are not. An activity that gives a status
  its own meaning keeps it, as [reading the branch rules](ci-and-review.md) and a refused merge do.

Why a plain 403 is final: it is a permission refused, which waiting does not grant.

## Control activities

None of the `record_*` activities, `notify`, `report_status` and `write_handoff` is reported as a step. What the factory
API refuses them fails them for good ([refused calls](#refused-calls)).

| Activities | What they do | Told in |
| --- | --- | --- |
| `record_run_started`, `record_run_finished` | The run's start, versions, outcome and end | [Run lifecycle](run-lifecycle.md) |
| `record_output`, `record_message`, `record_run_slot` | What the run produced, its conversation, its pool slot | [Run lifecycle](run-lifecycle.md), [runner pools](runner-pools.md) |
| `read_pool_hold`, `pause_misconfigured_pool` | What holds the run before a step that needs the runner; the pause for a machine not set up for its work | [Runner pools](runner-pools.md#pool-pause) |
| `record_gate_*`, `notify`, `wait_for_answer` | Gates, notifications, a person's answer | [Gates and notifications](gates-and-notifications.md) |
| `report_status` | The task's tracker, at each task event | [Task sources](task-sources.md) |
| `apply_proposal`, `open_plan_pr`, `merge_plan_pr` | A planning session's commit | [Planning](planning.md) |
| `open_change_set` to `merge_change_set`, reviews, replies | The change set on GitHub | [Change sets](change-sets.md) |
| `write_handoff` | The note left for the task's next run | [Run lifecycle](run-lifecycle.md) |
| `dispatch_github_runner`, `cancel_github_runner` | A `github` pool's job | [GitHub runners](github-runners.md) |
| `record_scores`, `record_exposure`, `read_experiment`, `read_comparison` | Scoring, experiments and comparisons | [Experiments and benchmarks](experiments-and-benchmarks.md) |

`record_run_started` stores the run's `worker_version`, `fact_version`, `home_sha` and `config_version`, those of the
version its worker serves, and the workflow's stage manifest, so a run keeps the graph of the version that ran it.

A failure to record a run's start or end is a warning, never the run's failure. `record_output` and `record_message`
write by key, so a retry is harmless.

`record_step_outcome` corrects a step after its activity reported it: the outcome and outputs of a `Script` whose result
does not match its output model, the tasks an Apply filed, or an interactive turn's timings, which it also logs as one
`interactive_turn_timing` event.

Both `record_step_*` activities find the row by `StepResult.step_id`, which the worker sets on every reported step's
result, apart from its `outputs`. It is `None` when the API could not create the row, and the correction is then
skipped.

`record_step_instructions` replaces a step's list of instructions with every one its session received, its context's and
then those taken while it ran. It is called once the step ended, only when some reached the running session.

`read_started_tasks` reads which tasks a planning commit edits a run has started, and `apply_proposal` reads it again
before it writes ([planning](planning.md), Started tasks).

`read_open_tasks` and `file_follow_ups` are the `follow_ups` step at a run's end ([planning](planning.md), Follow-ups).
The step reports what was created, appended, covered and rejected, the human tasks it filed for the run's human actions
included. A retry repeats nothing: the idea and the human tasks are found again by the proposal's marker, and each
section added to an idea carries `<!-- fact:follow-up <run id>/<n> -->`.

## Credentials of a control activity

A project's control activities run on credentials of the run they act for, never the App key or the service token. The
acting run is the run id of the activity's input and the workflow id Temporal gives, with the version's project.

Each API call carries a run token of the acting run. The runner asks the API for it, naming the project and the
workflow, so a workflow that lies about its run id gets nothing. A token is kept until 10 minutes before it expires and
asked again after a 401.

Each GitHub call uses a token the API mints for the acting run, narrowed to the project's repositories. Its permissions
are the `control` ones, the `merge` ones for `merge_change_set` and `merge_plan_pr` alone, and the `rerun` ones for
`rerun_ci` alone.

Both caches are keyed by the whole acting run, so a warm cache never hands a token to a workflow the API would refuse.

A call outside an acting run sends no token and fails: it never falls back to the process's credential. A refused run
token (403, 404, 409) is not retried. Presigned storage requests carry no credential, so no token reaches storage.

`fire_scheduled_task`, the activity of `fire_schedule`, is the one that acts for no run: it sends the runner's pool
tokens, and the API takes them for a task of their projects alone. `worker/tests/test_control_credentials.py` fails on a
control activity that names the App or the service token.

## Stop file

`fact dev` gives each process it starts `FACT_STOP_FILE=<data_dir>/run/<name>.stop`. The worker looks for the file every
0.5 s, and once it appears it stops as on Ctrl-C. Started without the variable, it watches nothing.

Why: Windows has no SIGTERM for a detached process, and a file works the same on every platform.

A graceful stop drains the workers and ends a running agent step `AGENT_INTERRUPTED`, which resumes its session at the
next start. On Windows the worker treats Ctrl-Break like Ctrl-C.
