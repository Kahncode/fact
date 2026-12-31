# fact's built-in workflows

The workflows that ship with fact and run on any project (`*.py`, each with its settings in `<name>.yaml`): `docs/spec/project-config.md`, Built-in workflows. How a runner loads and serves them is in `docs/as-built/builtin-workflows.md`.

- `edit.py`: AI edit, an interactive session in which a project's admin changes the project's `.fact/` with an agent and gets a PR to merge. Its tasks (`fact:<project>/edit-<n>`) name it, so they never route.
- `analyze.py`: an experiment's analysis, or a comparison's report. One read-only session reads the runs and answers the report, and one notification says what it recommends. Its tasks (`fact:<project>/analyze-<experiment>`, `fact:<project>/analyze-comparison.<id>`) name it too.
- `gate_chat.py`: a gate's chat. A person talks a gate through with an agent that proposes the gate's answer or, when they ask for new tasks or a spec change, a plan. It is a planning session on its own work branch, and only reads the gated run's. Its tasks (`fact:<project>/gate-<run id>.<gate id>`) name it too.
- `results.py`: a chat on a comparison, an experiment or a benchmark task. It starts as a discussion that changes nothing, and may end in one ending the person clicks: one that starts runs, or one that changes `.fact/` in the same chat and opens a PR. Its tasks (`fact:<project>/results-<subject>.<name>.<n>`) name it too.

## Rules

- These files follow the rules of any project's workflows (`.fact/workflows/README.md`). They ship with fact: a change takes effect with a new fact version, never by itself.
- Each run is a run of the project it works on, whose repository fact does not trust. The workspace is light, nothing of the repository runs on the runner's host, and the scripts that read it run in the sandbox.
- The chats run on Opus, else Astra (`first_usable`), and `analyze.py` on Claude Code alone, as one model has to judge every run.
- Claude Code's tools are listed in the code and hold no general shell. Never add one. Codex takes no such list: its value names no `tools`, which would start a sandbox that fails in the pool's container, and turns web search off.
- A prompt is read from `../prompts/`, in the runner's own copy of this folder, never from the workspace. One that writes `.fact/` gets fact's SDK snapshot with `$sdk_api`.
- `../project.yaml` holds a name and the `fact` range only, so the folder can be checked: it is no project's.
- There is no route hook: every task of a built-in workflow names it.
- fact never merges an AI edit's PR. A person does.

`uv run python -m fact.sdk.check builtin/.fact` checks the folder, as CI does. The workflow tests are in `worker/tests/`.
