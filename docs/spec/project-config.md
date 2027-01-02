# Project config

What a project decides about how its tasks run, where it is written, how projects share it, and how it stays apart from
the factory's own settings.

## Configuration as code

Everything that configures a project is code in its `.fact/` folder. The UI shows it and changes it only through a PR.

Config lives in git in two sets that never share a file:

- **Factory settings** (`fact.yaml`, overridden per deployment) hold what a deployment of fact decides: its machine and
  processes, its scheduler policy. Under `fact dev`, what belongs to one machine is in `fact.local.yaml`, never
  committed ([connecting a runner](connecting-a-runner.md#where-a-machines-own-settings-go)).
- **Project config** (`.fact/`) holds how a project's tasks run.

A project owns its config in its own source control. fact is a project of itself, so its own project config is its
`.fact/` and never `fact.yaml`.

The project registry is neither: registering a project is data in the factory's database, like creating a repository on
GitHub. No settings file lists projects.

Every factory, a local one included, reads a project's `.fact/` from its home on GitHub, never from a folder of its own
machine. Why: one way to read a project means a local factory behaves as the hosted one does, and the runs already took
their config from GitHub.

## Where projects live

Each project has a home repository that holds its `.fact/`:

| Path | Holds |
| --- | --- |
| `project.yaml` | Repositories and their merge order, task source, runner pools, sandbox, step limits, planning, experiments, classify paths, reviewers |
| `workflows/<name>.py` | The workflows, and the project's own step declarations |
| `workflows/<name>.yaml` | A workflow's settings ([Workflow files](#workflow-files)) |
| `hooks/<hook>.py` | Project hooks, `route` first ([workflow routing](workflow-routing.md)) |
| `prompts/`, `templates/` | Prompts, and the PR's description template |
| `schedules/<name>.yaml` | [Scheduled tasks](scheduled-tasks.md) |
| `scorers/` | [Scorers](experiments.md) |
| `sandboxes/` | [Sandbox images](sandboxes.md) |
| `repo.yaml` | One repository's own commands |

- A project with one repository has its home there.
- A project with several has a small dedicated config repository by default, such as `<product>-fact`, so changing a
  workflow never needs a PR on product code. Its home may also be one of its repositories.

### Each repository's commands

`setup`, lint, test and build commands are in each repository's own `.fact/repo.yaml`, so they change together with its
code.

`setup` runs once per run, right after the workspace is prepared. It should install the repository's git hooks too, so
commits in a workspace run them.

### What `project.yaml` sets

- `fact`: the range of fact versions the config works with ([workflow versions](workflow-versions.md)).
- `workflows.chat`: the workflow of every [chat](ui-chats.md), whatever opened it: New chat, New task, Plan, a gate's or
  a held task's Chat, AI edit, a chat on results. It is named as a scheduled task names its own. There are no categories
  of workflow.
- `step_defaults`: step limits (timeout, turns, permission mode, and for an agent step `max_continuations`, how often a
  session resumes past a limit) per step executor, over the defaults in the SDK's code
  ([monitors](observability.md#monitors)). It never sets a harness or a model, which only workflow code names (a person
  picks among those a chat's step [offers](harnesses.md#a-person-picks-among-the-choices-a-chat-offers)).
- `classify`: path globs added to those of every `ChangeSet` of the project. A shared workflow can then name no path
  ([change sets](change-sets.md)).
- `reviewers`: the GitHub logins asked for a review of the PRs of a task assigned to nobody, instead of the repository's
  owner ([reviews](reviews.md#who-is-asked-for-a-review)).
- `planning.direct_paths`: the only paths a planning session's commit may change.
- `pools`: the project's pools, any number, each with its priority; its runs use all of them, the highest first ([runner
  pools](runner-pools.md#a-projects-pools-have-priorities)).

How a change set merges is not here: each workflow sets it in its code, so two workflows of a project can differ.

## Workflow files

`.fact/workflows/<name>.yaml` configures the workflow its code calls `<name>`. Files starting with `_` are skipped, and
every field is optional:

```yaml
stages:                        # by stage id, or a `Checks` step's name
  implement: {prompt: implement}  # .fact/prompts/<name>.md, over the code's
  checks: {max_fixes: 3}       # the loop's fix limit; `prompt` is its fix prompt
  wait_for_ci: {max_fixes: 2}  # the ChangeSet's CI fix limit
```

A setting replaces what the workflow's code declares; without one the code's value holds.

The [check](workflow-versions.md) refuses a file that does not load, names no workflow, sets a stage its workflow does
not have, or names a prompt that does not exist.

## Shared workflows

A project may name a base in its `project.yaml` with `extends`: a `.fact/` tree its own is laid over. One change to the
base reaches every project that extends it, with no PR per project. Why: [Projects extend a
base](../adr/2026-12-13-projects-extend-a-base.md).

| Form | The base | It moves when |
| --- | --- | --- |
| `extends: stock` | fact's own `.fact/`, at the factory's version | fact's version moves |
| `extends: {repo: owner/name, ref: main, path: .fact}` | any repository of any account, at a branch, a tag or a commit | the ref moves |

- The two forms are told apart by their shape, never by a reserved name.
- `stock` always fits the SDK it runs on, since both are one commit. Each worker generation uses its own, so an upgrade
  drains with each run on its own base. Onboarding scaffolds `extends: stock`, and fact's own project is the stock and
  extends nothing.
- A repository's owner is trusted as with a GitHub Action: the project's owner chooses it and trusts what its
  maintainers merge. fact never interprets the ref.
- A private base is read only through the App installation of the home's own account, never another account's. A public
  one needs no token.
- A ref is resolved once per base however many projects extend it, and a run never fetches it.

### What a base gives

- A base gives `workflows/` with their settings, `hooks/`, `prompts/`, `templates/` and `scorers/`.
- `project.yaml`, `repo.yaml`, `schedules/` and `sandboxes/` are always the project's own. So are its
  [experiments](experiments.md#declared-by-the-project-alone): a base's code may read one, which does nothing in a
  project that does not declare it.
- A project's file replaces the base's file at the same path, whole. Nothing is appended, and no workflow of a base is
  subclassed.
- A base that extends another is refused: there is one level.

### Versions of a shared config

The config version covers the base and the project's `.fact/` together. A base that moves gives every project that
extends it a new version, checked and made current like a commit on the home, while the old one drains. A combination
the check refuses leaves the project on its current version.

A change for one project is a PR on its home. A change for all is a PR on the base's repository. fact can make both.

## Trust

Project workflow code runs on the project's own runner, never in a factory process, so any project may bring some
([project isolation](project-isolation.md)).

A project's workflows load only once it is active, its config merged on its home. Until then its `.fact/` is only ever
checked in a sandbox.

## Built-in workflows

Some workflows ship with fact and work on any project: `analyze` (an [experiment](experiments.md)'s report) and
`fire_schedule` (a [scheduled task](scheduled-tasks.md)'s fire).

- They are fact's code, from the fact version the runner runs, never from the project's `.fact/`, so a project's refused
  workflows never stop them.
- They run like the project's own: on its runner, in its namespace, on its pool, with credentials minted for the run, at
  its cost.
- A runner loads them for every project it serves whose `project.yaml` reads, versioned apart from the project's own, so
  a `.fact/` change never moves them and only an upgrade of fact does.
- `fire_schedule` only tells the API that a task is due, and has no run. An `analyze` run belongs to the project, as an
  internal task of it, and records that its workflow is built in. It is never scored, never in an experiment and never
  benchmarked, which measure the project's own workflows.

There is no factory project: fact runs nothing for a project on compute of its own ([fact never computes for a
project](../adr/2026-12-23-fact-never-computes-for-a-project.md)).

**Chats are the project's own workflow**, `chat` in the stock, never built in. A project whose newest `.fact/` is
refused still has its chats, on the version that is [current](workflow-versions.md). One with no version fact can run is
fixed with the person's own agent.

Why one workflow: a plan, an AI edit, a gate's chat and a chat on results were four copies of one conversation, each
with its own limits. Why the project's: how a team plans is theirs to change.

fact never merges a chat's `.fact/` PR. A person reviews it, and that review is the gate, so nothing checks its files on
GitHub as a planning commit is checked, which merges by itself.

## System names start with `_`

A name a person chooses, such as a project's, never starts with `_`. The system's own names do.

It is one check in name validation instead of a list of reserved names. Why: [URLs are namespaced, never
reserved](../adr/2026-11-30-urls-are-namespaced-never-reserved.md).

GitHub allows a leading `_` in a repository's name, so onboarding strips it from the project name it suggests.

Project names share one namespace across organizations, for good. An organization never enters a project's URL, so
adding organizations changes none.
