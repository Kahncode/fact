# Onboarding

How a new project is set up and goes live: what New project sends, the one rule that activates a project, and how its setup reuses AI edit. The registry is in [projects](projects.md), the target in [the spec](../spec/onboarding.md).

## New project

`GET /api/v1/github/repositories` lists the repositories the GitHub App reaches that the person may pick as a home: those they are `admin` on, or every one for a factory admin. Each names the project registered with it, if any.

`GET /api/v1/github/repositories/{owner}/{name}/config` says whether the default branch has `.fact/project.yaml`. New project asks for the task source only when it has none. It is 422 when the App cannot read the repository or the person is not `admin` on it.

`POST /api/v1/projects` takes a name, a home and one choice, the task source: `github` (default) or `internal`. An unknown choice is refused.

In one request, the route:

1. checks on GitHub that the person is `admin` on the home ([Auth](auth.md)), 403 otherwise;
2. refuses a name or a home another project has, 409;
3. reads the home (`read_home`), 422 when the App does not reach it, lacks `contents: write` or `pull_requests: write` there, or it is archived;
4. registers the project `onboarding`, with its home as its one repository, confirmed by the registrant;
5. makes it `active` if its home is ready, and stops there;
6. else opens its setup task with the choice stored on it, and starts it past the pool's cap.

A start that fails is said in the answer's `start_error`. The project and its task stay, and the page starts it again.

## Going live

`fact.api.onboarding_activation` holds the rule: an onboarding project whose home's `.fact/project.yaml` parses, with a `fact` range including this version, becomes `active`.

`activate` replaces the project's repositories with those the file names and sets the status. A repository beyond the home does not stop it: it waits to be [confirmed](projects.md#a-repository-is-confirmed-once). It creates fact's labels on the task repository when the tasks are GitHub issues; a failure there is only logged, since Settings can sync them again.

Three callers ask:

| Caller | When |
| --- | --- |
| `POST /api/v1/projects` | Right after registering |
| The webhook dispatch | A `push` to the home's default branch, once its head is recorded |
| `sync_and_start` | Each pass, for every onboarding project, so a lost delivery is recovered |

When its tasks are GitHub issues, the transaction that makes it live also asks for its [first sync](task-mirror.md#the-first-sync): the sync service reads its issues within seconds, then fills its pool. Once live, its `.fact/schedules/` is read at once, whatever its task tracker, so its scheduled tasks do not wait for a sync pass ([internal tasks](internal-tasks.md#reading-the-files)). A failure there only logs: the project stays live.

There is no route to activate a project, and no run takes part in it.

`GET /api/v1/projects/{project}/onboarding` returns the status and `config_problem`, why the `.fact/` the home has does not make it live. It reads GitHub, and the page asks it every 10 seconds while onboarding.

## The setup is an AI edit

The setup task is an edit session task of the factory project, `fact:_factory/edit-<n>`, whose stored choices name the new project (`onboarding_choices["project"]`) and whose workflow is `onboard` (`fact.api.ai_edit.create_setup_task`). So `GET` and `POST /api/v1/projects/{project}/edit` and its Discard work on it as on any [AI edit](builtin-workflows.md#ai-edit), and it closes once its PR merged or closed, as an AI edit's does: at once on the `pull_request` `closed` webhook, else at the task sync's next pass. Its run, ended `succeeded` with that PR open, holds nothing.

Two things differ while the project is onboarding:

- **A new edit is a setup.** `POST .../edit` with none open creates a task on `onboard` with the choice of the project's newest setup task. A start that fails keeps that task, which holds the choice.
- **The run is the factory's.** It runs on the factory's pool and its cost is the factory's. Access comes from the project its choices name.

The factory's pool serves every project, so a setup's session never shares a container with another's ([sandboxes](sandboxes.md#chats-share-a-container)).

The workflow's steps are in [the factory project](factory-project.md#onboarding).

## Abandoning

`POST /api/v1/projects/{project}/abandon` ends the onboarding and frees the name. It:

1. terminates the setup's active run and records it `stopped`;
2. with `close_pr`, closes the open PRs of the task's runs, and lists those it could not close;
3. closes the task `not_planned` and resolves its notifications;
4. deletes the project's rows, as [deleting a project](projects.md#deleting-a-project) does, and its Temporal namespace.

The run is terminated rather than cancelled because the project goes in the same request: nothing of the run may act on it afterwards.

It is 409 for a project that is not onboarding. Registering the name again opens a task of its own, on a branch of its own.

## The agent's tools

The agent must not run anything of a repository not yet trusted. Its session gets a fixed tool list and the mode that denies whatever the rules do not allow.

An allow list alone would restrict nothing, because the container's default mode skips every permission check. `git` can itself run code through hooks and config; the sandbox bounds that.

Its prompt comes from the factory's own version. The repository's prompts may lack the factory's, or hold others under the same names.

`scaffold` and `check` run `fact-scaffold` and `fact-check` of the worker's own fact version, which the runner installed ahead ([Factory project](factory-project.md)). Both come from one version, the factory's, and nothing is fetched while the person waits.

## `seed_home`

The one activity of its own, on the control worker with the GitHub App (`worker/src/fact/worker/activities/onboarding.py`). It gives an empty home a first commit, a `README.md` on the default branch, so the work branch has a base for its PR. A home with a commit is left as it is.
