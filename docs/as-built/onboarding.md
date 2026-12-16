# Onboarding

How a repository becomes an active project: what New project sends, the routes around an onboarding, the activities it runs and why its workflow is built as it is. The workflow's stages are in [the factory project](factory-project.md), the registry in [projects](projects.md), the target in [the spec](../spec/onboarding.md).

## New project

`GET /api/v1/github/repositories` lists the repositories the GitHub App reaches that the person may pick as a home: those they are `admin` on, or every one for a factory admin. Each names the project registered with it, if any.

`GET /api/v1/github/repositories/{owner}/{name}/config` says whether the default branch has `.fact/project.yaml`. New project asks for the task source only when it has none. It is 422 when the App cannot read the repository or the person is not `admin` on it.

`POST /api/v1/projects` takes a name, a home and two choices. The task source is `github` (default) or `internal`; the runner pool choice is `docker` (default) or `local`. An unknown choice is refused.

How the project merges and which agent it runs are not choices: they belong to the stock workflows the project extends.

The runner pool choice only fills the command that connects a runner. It is not written to the project's config, since a runner decides how it runs a pool.

In one request, the route:

1. checks on GitHub that the person is `admin` on the home ([Auth](auth.md)), 403 otherwise;
2. reads the home's default branch, 422 when the App cannot reach it;
3. registers the project `onboarding`, with its home as its one repository, confirmed by the registrant;
4. opens the task `fact:_factory/onboard-<name>` in the factory project, with the choices stored on it;
5. starts it as Run now does, past the pool's cap.

The default branch is read at once because a home without `.fact/` still needs a branch to clone and push to, and because this fails early on a home the App cannot reach. Nothing of the home's `.fact/` is read.

A start that fails is said in the answer's `start_error`, and the project stays.

The run, its task and its cost are the factory's. Its workspace holds the project's registered repositories. Its gates are answered by the project's admins ([Auth](auth.md)).

## Following, restarting, abandoning

`GET /api/v1/projects/{project}/onboarding` returns the task, its latest run, the stored choices and the pool a runner connects to.

`POST /api/v1/projects/{project}/onboarding/restart` starts a new run of the task with its stored choices, for the project's admins. It names the workflow itself, so only the first start is routed.

`POST /api/v1/projects/{project}/abandon` ends the onboarding and frees the name. It:

1. terminates the active run and records it `stopped`;
2. with `close_pr`, closes the open PRs of the task's runs, and lists those it could not close;
3. closes the task `not_planned` and resolves its notifications;
4. deletes the project's rows, as [deleting a project](projects.md#deleting-a-project) does, and its Temporal namespace.

The run is terminated rather than cancelled because the project goes in the same request: nothing of the run may act on it afterwards.

Both are 409 for a project that is not onboarding. Registering the name again opens the closed task again, so the factory keeps the earlier runs and their cost.

## Why the workflow is built this way

The stages of the `onboard` workflow are in [the factory project](factory-project.md#onboarding). These are the reasons behind them.

`scaffold` and `check` run fact's SDK from `main` through `uvx`, as a project's CI does. The sandbox has no copy of the factory's SDK, and both then come from one version.

`repair` gets the SDK's API snapshot of the worker's version while the check runs `main`'s, so a factory behind `main` repairs against an older SDK.

A home's `.fact/` written for another version of fact does not end the run at `detect`: the check names the range, and `repair` moves it.

A home whose `.fact/` is already valid needs no PR: approving `review` activates the project at once.

### The agents' tools

The onboarding agents must not run anything of a repository not yet trusted. Their sessions get a fixed tool list and the mode that denies whatever the rules do not allow.

An allow list alone would restrict nothing, because the container's default mode skips every permission check. `git` can itself run code through hooks and config; the sandbox bounds that.

Their prompts come from the factory's own version. The repository's prompts may lack the factory's, or hold others under the same names.

### Connecting a runner

The pool a runner joins is the `runner_pool` of the home's `.fact/project.yaml`, else `default` when the file is missing or does not parse. Pool tokens can be made for that pool only, until the project is active.

The first heartbeat of that pool answers the `connect` gate, with the machine's id. Choosing to connect later is a person approving the same gate.

A heartbeat that cannot answer it is logged, and the next one tries again while the gate is open.

### The gates' cards

The `review` and `connect` gates record which card shows them (`card`) and the project they are about (`subject`). The UI tells the cards apart by that detail, never by the stage or the words of the summary.

`connect` offers Connect a runner, which opens the project's onboarding view, and Connect later, never a rejection.

Why their own cards: with plain approve and decline buttons, declining `review` either asked for a rewrite or ended the run depending on the note, and declining `connect` did what approving did.

## Onboarding activities

The control worker runs these on the `control` queue, with the GitHub App, for the factory's workflow only (`worker/src/fact/worker/activities/onboarding.py`).

### `detect_home`

It reads the home in this order and stops at the first that applies:

1. `unreachable`: the App is not installed there;
2. `no_push`: the App lacks `contents: write` or `pull_requests: write`;
3. `archived`;
4. `registered`: another project has this home, or this project is already active;
5. `empty`: no commit;
6. `pr_open`: an earlier onboarding PR is open;
7. `no_fact`: no `.fact/project.yaml` on the default branch;
8. `fact`: the file is there, with whether it loads and accepts this version of fact.

The first four end the run `needs_human`, with the reason as the step's summary.

### `seed_home`

It gives an empty home a first commit, a `README.md` on the default branch, so the onboarding branch has a base for its PR. A home with a commit is left as it is.

### `activate_project`

It calls `POST /api/v1/projects/{project}/activate`, then closes the onboarding task as completed. Both are safe to repeat. The run records a `project` output, so one that activates without a PR ends `succeeded`.

The route reads the home's `.fact/project.yaml`, replaces the project's repositories with those it names and sets it `active`. It is 422 when the file cannot be read, which fails the step for good.

A repository beyond the home does not stop activation: it waits to be [confirmed](projects.md#a-repository-is-confirmed-once).

Activation creates fact's labels on the task repository when the tasks are GitHub issues. A failure there is only logged, since the project is already active and Settings can sync them.

### `repository_setup`

It reads the [setup checklist](projects.md#repository-setup) of the home and the task repository, and records it on the step for the onboarding view. It expects `ChangeSet`'s defaults of the merge settings, rather than parsing the branch's workflow code in the worker.

It always passes, and the run goes on even when the activity fails.
