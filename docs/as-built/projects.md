# Projects

Which projects exist and what can be done to one: the registry, the settings read from its home, confirming its repositories, pausing, visibility, the setup checklist and deletion. How a project gets in is [onboarding](onboarding.md); what can hold one is [project problems](project-problems.md).

## The project registry

The `projects` table is the registry: which projects exist is data, not configuration. A project's settings are its own `.fact/project.yaml` ([configuration](configuration.md)).

A project has a name, a home repository, its repositories, an optional path to a local checkout, a status, a pause and a visibility.

The path is only for a project on the machine of the API. Without one, the API reads `.fact/` from the home on GitHub, and a worker from the version it serves. A relative path resolves against the folder of `fact.yaml`.

The API's code reads the registry from the database (`api/src/fact/api/projects.py`). Nothing else reads `Settings.projects`.

Workers read it through the API, since a worker never touches the database: a runner from `GET /api/v1/runner/projects`, on each config round, so a new project is served without a restart.

A project is `onboarding` or `active`. The registry functions return active projects only, so the scheduler, the webhooks and the runners skip an onboarding one, and its [sync pass](task-mirror.md#phases) reads no tasks. What makes it active is in [onboarding](onboarding.md#going-live).

`GET /api/v1/projects` lists the viewer's projects with their status, and `GET /api/v1/projects/{project}` reads one.

No name a person chooses starts with `_` (422): that prefix is for what fact names itself, so no list of reserved names is needed. A name already taken is 409, whatever its case.

### Projects listed in `fact.yaml`

The committed `fact.yaml` lists none: a new local factory starts with no project, and a person adds each in the UI.

At start, in a development environment only, the API imports each project `fact.yaml` still lists whose name the registry lacks, and logs a deprecation warning. Elsewhere the list is ignored.

An existing project is never changed by the import, so one edited through the API keeps its values. A deleted project that `fact.yaml` still lists comes back at the next start.

Each start also refreshes the repositories of the active projects that have a local checkout. One whose config cannot be read keeps its rows, with a warning.

## Settings and workflows

`GET /api/v1/projects/{project}` returns the project and, by the viewer's access to it, what their role needs:

| Field | `read` | `write` | `admin` |
| --- | --- | --- | --- |
| `settings`, its `.fact/project.yaml` as JSON; `settings_error`, why it cannot be read | no | yes | yes |
| `pools`, its pools' keys, the highest priority first | no | yes | yes |
| `spend`, the day's spend against its [daily budget](runner-pools.md) | no | no | yes |

A field the viewer does not get is empty. With `read`, or for an onboarding project, the file is not read, so a visitor never makes fact call GitHub. The pools' runners are on `GET /api/v1/pools/{project}`, an admin's.

The projects list does not carry the settings, since reading them may call GitHub once per project.

`GET /api/v1/projects/{project}/workflows` lists each `.fact/workflows/<name>.yaml` with how each `ChangeSet` step of its code merges (method and auto-merge). A project that extends a base lists the base's files too, each naming its base, except those a file of its own replaces: the stock's come from the API's own `.fact/`, a repository base's from GitHub at its ref, so no runner needs to be connected (`api/src/fact/api/workflow_files.py`). A start takes its workflow's stage settings from the same files. During an upgrade the API's stock may be a version ahead of the one a runner still serves. An answer read from GitHub is kept for 180 seconds per project; a local checkout is read each time.

The merge settings come from the code's syntax tree, because the API never imports a project's code. A value that is not a literal, or a name bound to one, is null. One inherited from a class outside those files is not found.

A workflow that its code declares without a `.yaml` is listed too.

## A repository is confirmed once

A project's config may name repositories other than its home, and the GitHub App may be installed on repositories that belong to someone else. So a run gets a token only for a repository that someone who administers it has confirmed for the project.

The home is confirmed by the person who registers the project.

Activation and each new config version record every repository the config lists, without reading GitHub. A new one is unconfirmed; an existing one keeps its confirmation. A config change that adds no repository changes nothing, and a run never asks GitHub.

An unconfirmed repository gets no run token and no workspace clone, and no GitHub runners job runs from it. The config version that names it is still served.

What the API does itself with the App holds to the same list (`fact.api.repository_confirmations.project_repositories`): closing a replaced task's PRs, deleting a draft's branch, reading a change set's PRs, a default branch's checks, the setup checklist and the GitHub check. The App reaches every project's repositories, and a repository's name in a run's output or a config version is only what a runner said.

`GET /api/v1/projects/{project}/repository-confirmations` lists the ones waiting, for the project's admins, each with whether the viewer may confirm it and why not.

`POST /api/v1/projects/{project}/repositories/{owner}/{name}/confirm` records who confirmed it and when, once GitHub says they are `admin` on it now. Otherwise, or when GitHub does not answer, it is 403. A factory admin needs to be `admin` on it too.

A project on a local checkout belongs to the machine's owner: nothing of it waits for confirmation.

Recording a config version's repositories is `PUT /api/v1/runner/projects/{project}/repositories` for a runner, and `PUT /api/v1/projects/{project}/repositories` for the service. It also records the repository the project extends, whose pushes are then tracked, the scorers the version defines, and its chats' choices (`projects.chat_choices`). A runner reports [the harnesses the version needs](scheduler.md#which-harnesses-a-run-needs) apart.

## Pausing a project

While a project is paused, fact starts nothing in it by itself. The scheduler starts none of its tasks, scoring or benchmark runs, the foreman's pass writes no benchmark drift fill and tries no due analysis, and its Temporal Schedules are paused ([internal tasks](internal-tasks.md#a-paused-project)). Runs already going continue, and Run now still starts one. An [analysis](experiments-and-benchmarks.md#analysis) a person asked for still starts too, once no run is left to score before it.

Resuming makes the scheduled tasks that missed a fire due, in the same commit, then fills the free slots of its pools right after the response. It also makes the project's [pass](task-mirror.md#the-foreman) due at once, which starts a drift fill or an analysis whose cron fired meanwhile. The project's `held` list says it is paused, for the banner.

With nothing open, a paused project is [quiet](scheduler.md#a-quiet-project): fact does no background work for it.

Pausing a pool is separate ([runner pools](runner-pools.md)).

## A starved project

`GET /api/v1/projects` says which projects are `starved`: active, not paused, and with nothing to start. `fact.api.starved` rules a project out by, in order:

1. a run going, but one with an open Inbox item that asks a person something;
2. an open [problem](project-problems.md) that holds its runs, read from the stored problem or from the factory refusal naming it;
3. a ready task that nothing of its own holds.

Each reads only the projects the ones before left, so the list costs a fixed number of queries.

What holds runs is a stored problem that is an error, or any pause (`fact.api.project_problem_items.holds_runs`). A problem's severity is [the banner's](project-problems.md#stored-as-notifications), so a refused version does not hold a project while the previous one runs, nor a runner's problem while another runner of its pool works.

## Visibility

A project is `private` by default. `PUT /api/v1/projects/{project}/visibility` changes it, for its admins.

Making it public reads each repository's privacy from GitHub at that moment. It answers 409 naming every repository that is not public or that the App cannot read. Unreadable counts as not public, so a failure never publishes a project.

An API without a GitHub App answers the same 409, naming them all. An internal project is always 409. Making a project private always works.

Nothing about a repository's privacy is stored, and nothing checks it again: a repository made private later is not noticed.

What a public project shows is in [Auth](auth.md#public-projects).

## Checks on GitHub

`POST /api/v1/projects/{project}/github/check` mints a token for the home and each confirmed repository and returns what the App reached: installation, account and expiry, or the error, never the token. On a `github` pool it also says whether the App may dispatch the runner workflow and whether that file is on the default branch.

`POST /api/v1/projects/{project}/labels/sync` creates fact's labels on the task repository and fixes the colour and description of those that exist. It never deletes a label. It is 409 when the project has no GitHub issues, and 502 when GitHub fails.

### Repository setup

`GET /api/v1/projects/{project}/repository-setup` returns a checklist per confirmed repository: the home first, the task repository last when it is none of them. It is advice only: it blocks no run and changes nothing on GitHub.

Each repository has the same checks: the App's permissions, the merge settings fact's workflows need, deleting merged branches, fact's labels, a CI job that checks `.fact/`, the default branch's rules, and secret scanning. A check that does not apply to a repository passes and says so.

Each check is `passed`, `advice` (with the GitHub page to change it on) or `unknown`, when the App cannot read it. The answer is 200 even without an App.

The App access check links to the App's install page (`fact.core.github.app_models.install_url`, which onboarding's `install_url` uses too) when the App is not installed on the repository, its slug read from GitHub; the checklist adds the page it is shown on as `state` (`lib/github-install.ts`), so GitHub's return comes back there. Every other result of that check, and a slug GitHub does not answer, links to the repository's installation page, where new permissions are accepted and which GitHub leaves with no way back.

A default branch with classic branch protection is `unknown`, not advice: reading its required reviews needs the `Administration` permission, which fact never asks for. Rulesets are readable.

The merge check asks only that the workflows' merge methods are allowed: fact merges through the API and never uses GitHub's "Allow auto-merge". What the workflows need of the merge settings comes from their `ChangeSet` steps, and from the step's defaults (squash, auto-merge on) when they cannot be read. A value set by code is left out.

## Deleting a project

`DELETE /api/v1/projects/{project}` deletes a project and everything fact holds of it. The body repeats the name as a guard (422 when it differs). It is refused (409) while a run of it is open, an AI edit of it included.

It refuses an open run instead of stopping it, so the deletion stays one transaction. The project's row is locked first, so no run can start between the check and the delete.

The transaction removes its notifications, runs with all their records, instructions, scores, benchmarks, comparisons, task mirror rows, roles, audit rows, repositories and the project. It also removes the sync cursors of repositories no other project syncs, and the minimal task rows that only its tasks or runs needed. It revokes the tokens of the project's pools, whose rows stay so that the API can tell the runners still holding one, and deletes the pools' heartbeats ([pool tokens](runner-access.md#pool-tokens)). What blocks the other projects' tasks is [recomputed](task-mirror.md#what-is-computed) in the same transaction.

Only this explicit deletion, which onboarding's Abandon is too, removes history. Why: [History is never unlinked or deleted](../adr/2026-12-02-history-is-never-unlinked-or-deleted.md).

A new table keyed to a project or its runs must be added to `delete_rows` (`api/src/fact/api/project_delete.py`).

After the response, each at best effort and logged, it deletes the runs' artifacts, the step logs on the API's machine, the Temporal Schedules of its scheduled tasks, and its Temporal namespace. A Schedule that another project's row also asks for is kept; the next sync pass deletes any left without a row.

Nothing on GitHub changes.

A sync pass already running at that moment can still write mirror rows for the deleted project, until it next renews its hold (every 20 seconds), finds the project gone and stops. Nothing removes them, and a project created again under that name picks them up.
