# Onboarding

How a new project is set up and goes live: what New project sends, the one rule that activates a project, and the page with the prompt for the person's own agent. The registry is in [projects](projects.md), the target in [the spec](../spec/onboarding.md).

## New project

`GET /api/v1/github/repositories` lists the repositories the GitHub App reaches that the person may pick as a home: those they are `admin` on, or every one for a factory admin. Each names the project registered with it, if any.

`GET /api/v1/github/repositories/{owner}/{name}/config` says whether the default branch has `.fact/project.yaml`. New project asks for the task source only when it has none. It is 422 when the App cannot read the repository or the person is not `admin` on it.

`POST /api/v1/projects` takes a name, a home and one choice, the task source: `github` (default) or `internal`. An unknown choice is refused.

In one request, the route:

1. checks on GitHub that the person is `admin` on the home ([Auth](auth.md)), 403 otherwise;
2. refuses a name or a home another project has, 409;
3. reads the home (`read_home`), 422 when the App does not reach it, lacks `contents: write` or `pull_requests: write` there, or it is archived;
4. registers the project `onboarding`, with its home as its one repository, confirmed by the registrant, and the choice on the project (`projects.onboarding_choices`);
5. makes it `active` if its home is ready.

Nothing runs for it either way: fact runs nothing for a project before it has a runner of its own ([fact never computes for a project](../adr/2026-12-23-fact-never-computes-for-a-project.md)).

## Going live

`fact.api.onboarding_activation` holds the rule: an onboarding project whose home's `.fact/project.yaml` parses, with a `fact` range including this version, becomes `active`.

`activate` replaces the project's repositories with those the file names and sets the status. A repository beyond the home does not stop it: it waits to be [confirmed](projects.md#a-repository-is-confirmed-once). It creates fact's labels on the task repository when the tasks are GitHub issues; a failure there is only logged, since Settings can sync them again.

These callers ask:

| Caller | When |
| --- | --- |
| `POST /api/v1/projects` | Right after registering |
| The webhook dispatch | A `push` to the home's default branch, once its head is recorded |
| `sync_and_start` | Each pass, for every onboarding project that is not [quiet](scheduler.md#a-quiet-project), so a lost delivery is recovered |
| `POST /api/v1/projects/{project}/catch-up` | After the catch-up of a quiet one, as a person who may write to it opens it |

When its tasks are GitHub issues, the transaction that makes it live also asks for its [first sync](task-mirror.md#the-first-sync): the sync service reads its issues within seconds, then fills its pools. Once live, its `.fact/schedules/` is read at once, whatever its task tracker, so its scheduled tasks do not wait for a sync pass ([internal tasks](internal-tasks.md#reading-the-files)). A failure there only logs: the project stays live.

No run takes part in it.

## The page

`GET /api/v1/projects/{project}/onboarding` returns what the page's checklist and its prompt need: the status, `config_problem` (why the `.fact/project.yaml` the home's default branch has does not make it live, read from GitHub), `access_problem` (why fact could not read the home: GitHub failed, or the App is not there), the home and its default branch, the task source chosen, the pool the starter names, this factory's fact version, the [docs for agents](api.md#the-docs-for-agents) on the factory's own address (`docs_url`, under `ui.url`, the API's address without it) and the pages there are (`docs_pages`, the only ones the prompt's code can name), the `fact-check` command at the factory's commit (`fact.core.fact_check.check_line`, `main` when the commit is not known), whether webhooks are on, and the starter files (`fact.core.starter_config`, which `fact-scaffold` writes too).

`POST /api/v1/projects/{project}/onboarding/check` is **Check again**: it asks the activation rule now and returns the same answer. It needs `write` on the project, and is not audited: it does what a push does by itself. The page shows it while webhooks are off, and when fact could not read the home.

The web page (`web/src/routes/onboarding.tsx`) is the checklist: the App reaches the home, then the config step with the prompt (`components/onboarding/setup-prompt.ts`, the fix's when `config_problem` says something; an `access_problem` is shown and keeps the setup prompt, since nothing is known to be wrong in `.fact/`), then Connect a runner. Its query sits under the project's key, so the stream hint of a push recorded on the project (`home_pushed_sha`), or of the project going live, refetches it and the page moves on without a reload.

## Abandoning

**Abandon** is Delete project (`DELETE /api/v1/projects/{project}`, [deleting a project](projects.md#deleting-a-project)): nothing ran, so nothing is left, and the name is free again.
