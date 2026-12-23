# The factory project's workflows

The workflows of `_factory`, the project for the work fact does for itself: none today. How the project is registered and loaded is in `docs/as-built/factory-project.md`.

AI edit, an experiment's analysis and a gate's chat are fact's built-in workflows (`builtin/.fact/workflows/`), which run on each project's own runner as runs of that project. A new project's first `.fact/` is written by the person's own agent, never here (`docs/spec/onboarding.md`).

## Rules

- `../project.yaml` holds the name and the `fact` range only. The runner pool is the factory setting `factory.runner_pool`.
- No name a person chooses starts with `_`: that prefix is fact's own.

`uv run python -m fact.sdk.check factory/.fact` checks the folder, as CI does.
