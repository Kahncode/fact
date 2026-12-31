"""
fact's built-in workflows (`docs/spec/project-config.md`, Built-in workflows): `analyze`.

A second, `fire_schedule`, tells the API a scheduled task is due and has no run (`fact.worker.fire_schedule`). `analyze`
ships with fact in `builtin/.fact/` (`BUILTIN_DIR`) and runs on any project, as runs of that project: on its runner,
in its namespace, on its pool, at its cost. A runner loads it, at the factory SHA it runs, for every project it serves
whose `project.yaml` reads, as a worker deployment of its own, `builtin-<project>` (`builtin_queue`), so a `.fact/`
change or refusal never moves or stops it (`fact.worker.builtin_loader`). A run of one records it (`runs.built_in`):
it is never scored, in an experiment or benchmarked.

An analysis's tasks (`analyze-<experiment>`) are internal tasks of the project they work on (`fact.core.tasks`), each
naming its workflow, so none routes.
"""

from pathlib import Path

from fact.core.settings import REPO_ROOT

BUILTIN_DIR = "builtin"  # the folder of fact's repository holding the built-in workflows' `.fact/`
BUILTIN_QUEUE_PREFIX = "builtin-"  # `builtin-<project>`: each project's built-in workflows, a deployment of their own
ANALYZE_WORKFLOW = "analyze"  # an experiment's analysis (`builtin/.fact/workflows/analyze.py`)
BUILTIN_WORKFLOWS = frozenset({ANALYZE_WORKFLOW})


def builtin_root(root: Path | None = None) -> Path:
    """Return the folder holding the built-in workflows' `.fact/` in the factory checkout at `root` (this one's)."""
    return (root or REPO_ROOT) / BUILTIN_DIR


def builtin_queue(project: str) -> str:
    """Return the task queue (and worker deployment name) of `project`'s built-in workflows."""
    return f"{BUILTIN_QUEUE_PREFIX}{project}"


def is_builtin_workflow(workflow: str | None) -> bool:
    """Whether `workflow` names one of fact's built-in workflows."""
    return workflow in BUILTIN_WORKFLOWS
