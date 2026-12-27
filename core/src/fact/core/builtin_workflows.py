"""
fact's built-in workflows (`docs/spec/project-config.md`, Built-in workflows): `edit`, `analyze`, `chat` and `results`.

A fifth, `fire_schedule`, tells the API a scheduled task is due and has no run (`fact.worker.fire_schedule`). The four
ship with fact in `builtin/.fact/` (`BUILTIN_DIR`) and run on any project, as runs of that project: on its runner,
in its namespace, on its pool, at its cost. A runner loads them, at the factory SHA it runs, for every project it serves
whose `project.yaml` reads, as a worker deployment of their own, `builtin-<project>` (`builtin_queue`), so a `.fact/`
change or refusal never moves or stops them (`fact.worker.builtin_loader`). A run of one records it (`runs.built_in`):
it is never scored, in an experiment or benchmarked.

AI edit's (`edit-<n>`), an analysis's (`analyze-<experiment>`), a gate's chat's (`gate-<run id>.<gate id>`) and a results
chat's (`results-<subject>.<name>.<n>`) tasks are internal tasks of the project they work on (`fact.core.tasks`), each naming its workflow, so none routes.
"""

from pathlib import Path

BUILTIN_DIR = "builtin"  # the folder of fact's repository holding the built-in workflows' `.fact/`
BUILTIN_QUEUE_PREFIX = "builtin-"  # `builtin-<project>`: each project's built-in workflows, a deployment of their own
EDIT_WORKFLOW = "edit"  # AI edit (`builtin/.fact/workflows/edit.py`), its session tasks' workflow
ANALYZE_WORKFLOW = "analyze"  # an experiment's analysis (`builtin/.fact/workflows/analyze.py`)
GATE_CHAT_WORKFLOW = "chat"  # a gate's chat (`builtin/.fact/workflows/chat.py`)
# a chat on a comparison, an experiment or a benchmark task (`builtin/.fact/workflows/results.py`)
RESULTS_CHAT_WORKFLOW = "results"
BUILTIN_WORKFLOWS = frozenset({EDIT_WORKFLOW, ANALYZE_WORKFLOW, GATE_CHAT_WORKFLOW, RESULTS_CHAT_WORKFLOW})


def builtin_root(root: Path | None = None) -> Path:
    """Return the folder holding the built-in workflows' `.fact/` in the factory checkout at `root` (this one's)."""
    if root is None:
        from fact.core.settings import REPO_ROOT  # noqa: PLC0415 - settings import `experiments`, which imports this

        root = REPO_ROOT
    return root / BUILTIN_DIR


def builtin_queue(project: str) -> str:
    """Return the task queue (and worker deployment name) of `project`'s built-in workflows."""
    return f"{BUILTIN_QUEUE_PREFIX}{project}"


def is_builtin_workflow(workflow: str | None) -> bool:
    """Whether `workflow` names one of fact's built-in workflows."""
    return workflow in BUILTIN_WORKFLOWS
