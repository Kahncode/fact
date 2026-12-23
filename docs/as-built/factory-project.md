# The factory project

`_factory` is the project for the work fact does for itself. It has no workflow today, so nothing runs in it. This page covers how it is registered and loaded.

AI edit, an experiment's analysis and a gate's chat are not the factory's: they are fact's built-in workflows, which each project's own runner serves, and their runs are the project's ([built-in workflows](builtin-workflows.md)). A new project's first `.fact/` is no work of the factory's either: the person's own agent writes it ([onboarding](onboarding.md)).

## Registration

The API registers the factory project at every start when it is missing, else points it again at the `factory/` folder of the checkout it runs from. Its home is the repository of the `upgrade.repository` setting, and its organization `_factory`, which makes it internal ([projects](projects.md)).

Every name of fact's own starts with `_`, and no name a person chooses may: `POST /api/v1/projects` answers 422 naming the rule. The factory's name can then never be taken, with no list of reserved names to keep. New project suggests the repository's name without its leading underscores.

Its `.fact/` ships in `factory/.fact/`, so it changes only with an upgrade of fact. Its `project.yaml` holds the name and the `fact` range only: no repository, no tracker, no pool.

That file is parsed as the factory's because of where it is loaded from, never because of the name written in it.

Its runner pools are the factory setting `pools`, put into its config wherever that is read. Its runs use all of them, by priority, as any project's do.

`python -m fact.sdk.check factory/.fact` checks it in CI. It may hold no workflow, and needs no route hook.

The UI shows its settings read-only. Its runners are on Admin's Pools page.

## Loading

A worker loads the factory project from its own checkout of fact, never from a clone of a home. An installed runner, which has no checkout, fetches the factory's commit.

Its config version is the git tree hash of `factory/.fact`, so its build id is `<factory SHA, 12 characters>+<tree hash>`. Its queue is `wf-_factory`.

The worker's config polling skips it: a new version comes only with a new worker generation ([workflow versions](workflow-versions.md)).

With no workflow it loads and no Temporal worker serves it (`fact.worker.generation.load_projects`). With one, the control worker would serve its workflows, and a runner its workspaces, on the factory's own pools (`_factory/*`) alone.
