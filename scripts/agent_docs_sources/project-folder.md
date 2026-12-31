# The `.fact/` folder

A project's `.fact/` is a folder at the root of its home repository: the repository that holds the project's config.
A project with one repository has it there. Everything fact does for the project comes from this folder on the home's
default branch; fact reads nothing of it from anywhere else. How each part is written is in [The config](config.md),
[Workflows](workflows.md) and [Sandboxes](sandboxes.md), and [The check](check.md) says whether fact can read it all.

| Path                       | Holds                                                                                                                                |
| -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------ |
| `project.yaml`             | The project: its name, the `fact` range, its repositories, task source, runner pools, sandbox, planning, classify paths, experiments |
| `repo.yaml`                | The home repository's own commands: `setup`, `lint`, `test`, `build`, each a list of argv lists                                      |
| `workflows/<name>.py`      | A workflow, a `fact.sdk.Workflow` subclass decorated with `@workflow("<name>")`                                                      |
| `workflows/<name>.yaml`    | That workflow's settings: per stage id, its `prompt` and `max_fixes`                                                                 |
| `hooks/route.py`           | The `route` hook: the one function that picks the workflow of each task's run                                                        |
| `prompts/<name>.md`        | A prompt an agent step is given; `prompts/<name>.schema.json` adds fields to its answer                                              |
| `prompts/shared/<name>.md` | A text several prompts include whole, where a prompt names `$$shared_<name>`                                                          |
| `templates/pr_body.md`     | The description of the pull requests a run opens                                                                                     |
| `schedules/<name>.yaml`    | A scheduled task: a cron, a workflow and a prompt or a body                                                                          |
| `scorers/<name>.py`        | Scorers, which score runs for experiments                                                                                            |
| `sandboxes/<name>/`        | A sandbox image of the project's own: its `Dockerfile`, built on fact's stock image                                                  |

Files starting with `_` in `workflows/`, `hooks/` and `scorers/` are not loaded.

## A project on fact's stock workflows

`extends: stock` in `project.yaml` lays the project's `.fact/` over fact's own: its `workflows/`, `hooks/`,
`prompts/`, `scorers/` and `templates/`, at the version of fact the factory runs. Such a project needs two files:

- `project.yaml`, with `extends: stock`;
- `repo.yaml`, with the commands its CI runs.

A file the project adds at a path the base has (`prompts/implement.md`) replaces the base's whole, and no longer
follows fact's updates: add one only when the project needs it to differ. `project.yaml`, `repo.yaml`, `schedules/`
and `sandboxes/` are always the project's own. The stock workflows are:

- `standard`, which every task runs: implement, lint and test with fixes, a review, then a pull request through CI
  and review to its merge;
- `chat`, the project's chats, which may end in an answer, a plan (specs and tasks), a PR of `.fact/`, or a plan and
  that PR, named by `workflows.chat`;
- `report`, for a scheduled task that reads the repositories and files what it finds as planned tasks.

## The commands

`repo.yaml` holds the commands of the repository it is in, so they change with its code. Take them from the
repository's CI workflows first, as those are known to pass, then from its package manifests and its README. `setup`
runs once per run, right after the workspace is cloned: it installs the dependencies, and the repository's git hooks
if it has any. A command is an argv list, never a shell string:

```yaml
setup:
  - [uv, sync, --locked]
test:
  - [uv, run, pytest]
```

## The sandbox

Every run runs in a container. Without a `default_sandbox` in `project.yaml` (and no workflow naming a `sandbox`) it
is fact's stock image, which is enough for most repositories. A sandbox of the project's own is a folder
`sandboxes/<name>/` with a `Dockerfile` built on the stock image, named by `default_sandbox: <name>`.
[Sandboxes](sandboxes.md) says what the stock image holds and how to write one.
