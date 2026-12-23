# The factory project

`_factory` is the project for the work fact does for itself: onboarding a project. This page covers how it is registered and loaded, and its `onboard` workflow. The design is in [onboarding](../spec/onboarding.md).

AI edit, an experiment's analysis and a gate's chat are not the factory's: they are fact's built-in workflows, which each project's own runner serves, and their runs are the project's ([built-in workflows](builtin-workflows.md)).

## Registration

The API registers the factory project at every start when it is missing, else points it again at the `factory/` folder of the checkout it runs from. Its home is the repository of the `upgrade.repository` setting, and its organization `_factory`, which makes it internal ([projects](projects.md)).

Every name of fact's own starts with `_`, and no name a person chooses may: `POST /api/v1/projects` answers 422 naming the rule. The factory's name can then never be taken, with no list of reserved names to keep. New project suggests the repository's name without its leading underscores.

Its `.fact/` ships in `factory/.fact/`, so it changes only with an upgrade of fact. Its `project.yaml` holds the name and the `fact` range only: no repository, no tracker, no pool.

That file is parsed as the factory's because of where it is loaded from, never because of the name written in it.

Its runner pool is the factory setting `factory.runner_pool`, put into its config wherever that is read.

`python -m fact.sdk.check factory/.fact` checks it in CI.

The UI shows its settings read-only. Its runners are on Admin's Pools page.

## Loading

A worker loads the factory project from its own checkout of fact, never from a clone of a home. An installed runner, which has no checkout, fetches the factory's commit.

Its config version is the git tree hash of `factory/.fact`, so its build id is `<factory SHA, 12 characters>+<tree hash>`. Its queue is `wf-_factory`.

The worker's config polling skips it: a new version comes only with a new worker generation ([workflow versions](workflow-versions.md)).

A runner serves it on the factory's own pools (`_factory/*`) alone. A runner builds fact's stock image for it when a `docker` pool may run it. Without Docker the image is left out with a warning, and only a setup on that pool fails.

A factory run reads its prompts from the worker's own copy of `factory/.fact/prompts/`, never from the workspace.

A prompt naming `$sdk_api` gets fact's SDK snapshot (`sdk/api-snapshot.json`): the public names and signatures of `fact.sdk`, the schemas of `.fact/project.yaml` and of a schedule file, the step and harness protocols, and the sandbox contract.

## Whose run it is

A setup's run is the factory's: on its pool and at its cost, as the new project has no runner and no budget yet. Access to it comes from the project it onboards, named in its task's stored choices (`onboarding_choices["project"]`, `fact.core.onboarding.onboarded_project`). Writing on it needs `admin` there, while that project's members and viewers read it. Whoever registered a project can therefore act on its onboarding with no role on `_factory`.

It uses a light workspace: the project's registered repositories, no setup command, nothing of the repository executed. Why: [Project code never runs in the factory](../adr/2026-12-04-project-code-never-runs-in-the-factory.md).

The agent of a setup reads, searches and edits files and runs git. It has no general shell, so it runs none of the repository's code; what git itself could run through hooks or config stays in the sandbox.

The route hook sends a task of work type `onboard` to `onboard` and refuses any other. Every task it has today names its workflow, a setup's included, so none routes.

## Onboarding

`onboard` is AI edit on a repository with no usable `.fact/` yet: the same session task, with a starter written first and a prompt of its own. The routes around it, and how the project goes live, are in [onboarding](onboarding.md).

New project's one choice, the task source (`github` or `internal`), is stored on the task and reaches every run of it. How the project merges and which agent it uses are the stock workflows'. A request naming another choice is refused; a retired choice stored on an older task is ignored.

The setup task is `fact:_factory/edit-<n>` on the `onboard` workflow. An empty home first gets a commit with a README (`seed_home`), so the PR has a base.

`scaffold` runs `fact-scaffold` in the sandbox. It writes `.fact/project.yaml` and `.fact/repo.yaml` where they are missing, and nothing else: the project extends `stock`, so its workflows, hooks and prompts are fact's. A resumed draft's branch has them already and keeps what its agent changed. Why: [Projects extend a base](../adr/2026-12-13-projects-extend-a-base.md).

The scaffolded `project.yaml` names the home as its one repository, its GitHub issues as the tasks or none, one pool `default` with 2 concurrent runs, the stock planner, the default planning paths and an empty `classify:`. It leaves out how a runner runs the pool, which each runner decides.

`talk` is the interactive step, on the prompt `onboard`. The agent speaks first: it fills in both files from the CI workflows, then the manifests, then the README, and shows the commands with where each came from. After each turn `check` runs `fact-check .fact` in the sandbox, since this `.fact/` is not trusted yet, in the background after the reply, and a failure starts the agent's own fix, as AI edit's does ([built-in workflows](builtin-workflows.md#ai-edit)).

**Open PR** opens the PR and ends the run `succeeded`, as AI edit's does. A message after that starts a new session on the same branch, which skips the starter.

The sandbox runs `fact-scaffold` and `fact-check` of the worker's own fact version, which the runner installed ahead. Their `Script` steps name the command alone (`run=["fact-check", ".fact"]`). The `script_step` activity resolves a command of `fact.core.fact_check.FACT_TOOLS` to the copy the runner installed (`fact.worker.fact_tools`, `Runner.fact_tool`):

- A `docker` runner keeps it beside `fact-harness` in the read-only harness volume of the factory SHA (`fact.worker.runners.sandbox_harness`), which installs `fact-sdk` there too.
- A `local` runner takes it from the worker's own environment: the runner's version venv, or a checkout's.

Nothing is fetched during a turn, and the check reports the worker's version, the one `$sdk_api` names. When the runner has no copy, the step fails at once and names how to install it.

Why not `uvx` from fact's `main`: every turn would fetch `main` and the first would build it, measured at 7 to 20 s a turn, and the check would run against `main` rather than the factory's version.
