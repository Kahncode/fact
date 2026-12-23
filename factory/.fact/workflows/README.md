# The factory project's workflows

The workflows of `_factory`, the project for the work fact does for itself (`*.py`, each with its settings in `<name>.yaml`). How they work, and how the project is registered and loaded, is in `docs/as-built/factory-project.md`.

- `onboard.py`: a new project's first `.fact/`: an AI edit session (`builtin/.fact/workflows/edit.py`) with a starter written first. Its tasks name it, so they never route; the route hook (`../hooks/route.py`), which every project must have, knows no other.

AI edit, an experiment's analysis and a gate's chat are fact's built-in workflows (`builtin/.fact/workflows/`), which run on each project's own runner as runs of that project.

## Rules

- These files follow the rules of any project's workflows (`.fact/workflows/README.md`). They ship with fact: a change takes effect with a new worker generation, never by itself.
- Each run works on its subject, another project's repository, which fact does not trust. The workspace is light, nothing of the repository runs in a factory process, and the scripts that read it run in the sandbox.
- The agents' tools are listed in the code and hold no general shell. Never add one.
- A prompt is read from `../prompts/`, in the worker's own checkout, never from the workspace. One that writes `.fact/` gets fact's SDK snapshot with `$sdk_api`.
- `../project.yaml` holds the name and the `fact` range only. The runner pool is the factory setting `factory.runner_pool`.
- No name a person chooses starts with `_`: that prefix is fact's own.
- fact never merges a setup's or an AI edit's PR. A person does.

`uv run python -m fact.sdk.check factory/.fact` checks the folder, as CI does. The workflow tests are in `worker/tests/`.
