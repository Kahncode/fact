# GitHub runners

How a run on a `github` pool gets a GitHub Actions job as its runner: the dispatch, the job, its credentials, its public
log and its time limit. How to add the workflow to a project is in [the guide](../guides/github-runner-setup.md).

A `github` pool has no long-lived runner of its own. Each run gets one job, on a GitHub-hosted machine, which serves
that run alone and is gone with it.

The project's workflows and control activities still run on a long-lived runner of one of the project's pools, so a
`github` pool takes no run while none is connected ([workers](workers.md)).

A `github` pool may stand beside other pools, such as a lower priority one that takes work while a person's machine is
off. fact's built-in workflows never run on it.

## Dispatch

The start, or a later slot grant, tells the run its pool and that pool's runner workflow name (`fact-runner.yaml` unless
the pool names another). Before the run's first workspace on it, the run's workflow calls `dispatch_github_runner`.

The activity dispatches that workflow on the home's default branch, with three inputs: the run id, the factory SHA and
the home SHA. An input is never a secret.

GitHub's answer to a dispatch carries no run id. fact finds the Actions run by its name, `fact run <run id>`, which the
workflow's `run-name` must give, waiting up to 60 s for GitHub to list it.

The Actions run is then recorded in the table `github_dispatches`. The job's exchange of credentials checks that record.

A runner holds no App key, so a project's version asks the API to find, dispatch and cancel, with the run's token. The
API dispatches with its App and writes the record itself, so a run's own credential never writes it. It takes only the
project's runner workflows in its confirmed repositories, and cancels only the Actions run recorded for the run.

### One dispatch per run

An attempt that dispatched says so in its heartbeat. A later attempt that sees it only looks for the Actions run, and
fails for good when there is still none, naming the missing `run-name`.

Why a heartbeat: it is the only state one attempt hands to the next without a second record to write and clean up. A run
that never shows is almost always a workflow without the `run-name`, which no retry fixes.

A retry without that mark first looks for an Actions run an earlier attempt may have made, for the same 60 s, and
dispatches only when there is none. One gap remains: a dispatch whose answer was lost before the heartbeat can be made
again if GitHub has not listed the first within that time.

A dispatch call that got no answer, or a GitHub server error, has an unknown outcome, so the API answers 500 with the
reason, never 502: the worker's client sends a request again on a 502 (`fact.core.http_retry`), which could start a
second job. A 500 it does not send again, and the activity's next attempt looks before it dispatches. A failure before
that call (the token), and a refusal GitHub answers, are a 502.

### The run's queue

Every workspace activity of the run goes to `runner-github-<run id>`, which only its job polls. After a long wait tore
the workspace down, the next one is prepared on the same queue when the run is granted the same pool. Granted another,
the run first ends its job (`GitHubRunner.leave`); granted a `github` pool again later, it dispatches a new one.

### The end

At the run's end, stopped included, `cancel_github_runner` cancels the Actions run, best effort; one already completed
is left as it is. A run stopped while its dispatch was in flight has no Actions run id yet, so it is looked up by its
name first.

The run tears no workspace down at its end. The job's machine goes with the cancel, and a teardown on a queue that no
job polls any more would wait forever.

A forced stop does not cancel the Actions run. The API refuses the ended run's token, so the job ends by itself.

## The job

The runner workflow checks out the home at the run's home SHA and fact at its factory SHA, installs fact, and runs `fact
runner --github-run <run id> --job <factory SHA> <home SHA>` (`worker/src/fact/worker/github_job_role.py`). The template
is `worker/src/fact/worker/templates/fact-runner.yaml`.

The job runs the version's workspace activities with the `docker` runner, its machine as the host. It loads the home's
`.fact/` under the same build id as the run's version.

It polls the run's queue alone: no pool queue, no slots, no heartbeat.

It builds the run's sandbox images with GitHub's build cache, one scope per sandbox, as the machine starts with none. An
image built on the stock image is built with `docker buildx bake`, the stock image a target of the same file, and an
image whose cached layers are a week old is built again without the cache
([sandboxes](sandboxes.md#images-built-on-it)).

It asks the API for the run's status every 30 s, and exits 0 once the run is finished or its token is refused. Why the
API: the job's Temporal JWT cannot describe a workflow.

It exits 1 when it cannot serve the run, such as without Docker or without a connection to Temporal.

### Credentials

None of fact's own credentials is an Actions secret. The job asks GitHub for an OIDC token and exchanges it with the API
for the run's Temporal JWT, its run token and its project ([runner credentials](runner-access.md)).

It refuses to go on with credentials of another run, on a fact that is not the run's factory SHA, or for a project that
declares no `github` pool.

Every API call carries the run token: step records, artifact URLs, GitHub tokens, the run's status. The Temporal JWT is
renewed by exchanging a fresh OIDC token.

The harnesses' secrets are the project's own Actions secrets. The workflow passes them all in `FACT_SECRETS`, and the
job takes that variable out of its environment at start, so no command it starts inherits them. Each is given only to
the command whose harness references it.

A session whose harness references a secret the repository does not set pauses the pool until a person resumes it
([runner pools](runner-pools.md#runner-configuration-errors)).

### The public log

Anyone can read the Actions log of a public repository. Only the run id, step names, outcomes and exit codes reach it.

Everything else goes to the job's log file: the process's output and error streams, whatever its subprocesses print, and
every structured log line. Redirecting the file descriptors themselves keeps a subprocess that inherits them off the
public log.

The file is uploaded as it grows to `runs/<run id>/github-job/job.log` in the artifact store, scrubbed.

A value printed publicly must be an identifier in which the secret scan finds nothing; any other shows as `?`, and all
of them do when the scan fails.

A failure is logged with its traceback in the job's log, never in the public one.

### The 6-hour limit

GitHub ends a job after 6 hours. The workflow's first step records when the job started, and every workspace handle the
job prepares carries that time.

The run's workflow enforces the limit (`sdk/src/fact/sdk/github_runner.py`):

- From the pool's `job_deadline_margin` (30 minutes) before the limit, the run starts no step, a gate or a review round
  included.
- A workspace activity still running at the limit is cancelled.
- Past the limit no workspace activity is scheduled, not even a checkpoint, as nothing polls the queue any more.

Each ends the run `needs_human` with "GitHub runner job limit reached". The branch keeps what its checkpoints pushed;
the cancelled step's unpushed commits are lost.

Why the workflow and not the job: only the workflow knows where steps begin and can end the run cleanly, while a job
that stopped polling would leave the run waiting. The margin comes from the run's input, as the job's own settings may
be another overlay.
