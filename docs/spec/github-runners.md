# GitHub runners

A runner pool made of GitHub Actions jobs, one per run, in the project's own repository. Setting one up is in the [GitHub runner setup guide](../guides/github-runner-setup.md).

## What they are for

GitHub runners are for public projects only. GitHub-hosted runners are free there, and GitHub's terms allow an agent that develops the repository's own issues, provided the job runs in that repository.

There is never a shared runner repository, and a job never computes for another project.

The job's virtual machine is the `docker` runner's host: the worker runs on the machine and the agent in a container, as on any other `docker` machine.

One job serves one run, for the whole run, under GitHub's limit of 6 hours.

Nothing stays connected between runs, so a project on such a pool also needs a long-lived runner for its workflows: [runner pools](runner-pools.md).

## The pool

A pool is of this shape when its entry in `.fact/project.yaml` says `type: github`. The entry also names the runner workflow (`workflow`, `fact-runner.yaml` by default), its cap (`max_concurrent_runs`, [required](scheduling.md#caps)) and its `job_deadline_margin`.

The pool has no runners of its own, so the scheduler waits only for its cap, never for a runner's free slot.

The cap stays well below the account's limit on concurrent jobs, which the project's own CI shares.

## Dispatch

The project commits the runner workflow fact documents, `.github/workflows/<workflow>`.

Before the run's first workspace, a control activity asks the API to dispatch that workflow on the home repository's default branch. The API holds the GitHub App, which needs `actions: write`, and dispatches only the project's runner workflows in its confirmed repositories.

The workflow names each Actions run `fact run <run id>`. The API finds the run by that name and records its id in the dispatch record, which the credentials exchange checks.

The API writes the dispatch record itself, so a run's own credential never writes what vouches for it.

A run's workflow is dispatched at most once. A retry finds the Actions run an earlier attempt created. It fails for good when an attempt dispatched but the workflow lists no run of that name.

Dispatch inputs carry only the run id, the factory's commit and the home's commit, never a secret. Inputs are visible on a public repository and are not masked.

Every step on the run's workspace goes to the run's own queue, which only that job polls.

When the run ends, or is stopped even while its dispatch is in flight, an Actions run still going is cancelled. Its machine goes with it, so nothing is torn down there.

The project's GitHub check says whether the App has `actions: write` and whether the runner workflow is on the default branch.

## The job

The job installs fact at the factory's commit, so it runs the build its run is pinned to.

It builds the run's sandbox image from the home's commit, with GitHub's build cache and no registry, then starts a runner worker that polls only that run's queue.

Every workspace step runs in the run's container exactly as on a `docker` machine, the push included.

## Credentials

The job asks GitHub for an OIDC token and exchanges it at the fact API.

The API accepts the token only from the runner workflow on the default branch, for a run it dispatched that is still active. A workflow file pushed to another branch cannot obtain credentials.

The exchange gives that run's Temporal token and a session credential valid for that run alone, with which the job gets push tokens on demand and artifact upload URLs.

fact's own credentials are never in Actions secrets.

The harnesses' secrets are the project's. Its owner sets them as the repository's Actions secrets, and the runner workflow passes them to `fact runner` (`${{ toJSON(secrets) }}`), which fills each harness's references from them: [harnesses](harnesses.md).

## Public logs

Anyone can read an Actions log on a public repository, and GitHub masks only registered secrets, not the tokens a job fetches.

The job therefore logs only the run id, step names and exit codes. Command output and transcripts go straight to the artifact store.

## Time limit

The job records its start in the runner workflow's first step.

From the pool's `job_deadline_margin` (30 minutes) before GitHub's limit, the run starts no new step. A step still running at the limit is cancelled.

The run then ends `needs_human` with the reason "GitHub runner job limit reached", its branch keeping what its checkpoints pushed, as when a machine disappears.

A run waiting on a person holds no workspace on any pool, so it does not hold its job either.

## Leaving GitHub runners

A project moves to another pool by giving it a higher priority, should GitHub disable Actions on the repository. Its next run starts there and nothing else changes.
