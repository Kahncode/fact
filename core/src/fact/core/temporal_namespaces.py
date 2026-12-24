"""
Which Temporal namespace a project's runs live in (`docs/spec/project-isolation.md`, Project isolation).

Each project has its own namespace on the factory's one Temporal server, `fact-<project>`, so a runner's Temporal JWT
(`<namespace>:worker`) reaches only the projects whose pools it serves. A scheduled task's Temporal Schedule and the
`fire_schedule` workflow it starts live there too: no namespace is the factory's own.

A run row knows its project (`runs.project_id`), so the run's namespace is never stored: it is `project_namespace` of
that project's name. The API registers a project's namespace, idempotently (`fact.api.temporal_namespaces`): every active
project's at its start, so an emptied Temporal gets them back, a new one's when it registers and when it activates it,
and before it issues a runner a Temporal token for it.
"""

from collections.abc import Iterable

from fact.core.activity_contract import WORKFLOW_QUEUE_PREFIX
from fact.core.builtin_workflows import BUILTIN_QUEUE_PREFIX

PROJECT_PREFIX = "fact-"  # a project's namespace: the prefix and its name (`fact.core.project_names.PROJECT_NAME`)


def project_namespace(project: str) -> str:
    """Return the namespace of `project`'s runs, `fact-<project>`."""
    return f"{PROJECT_PREFIX}{project}"


def namespaces(projects: Iterable[str]) -> list[str]:
    """Return the namespaces of `projects`, each once, sorted."""
    return sorted({project_namespace(project) for project in projects})


def deployment_project(deployment: str) -> str | None:
    """Return the project a worker deployment is of (`wf-<project>`, `builtin-<project>`); None when it is neither."""
    for prefix in (WORKFLOW_QUEUE_PREFIX, BUILTIN_QUEUE_PREFIX):
        if deployment.startswith(prefix):
            return deployment.removeprefix(prefix)
    return None


def deployment_namespace(deployment: str) -> str:
    """Return the namespace of a project's worker deployment (`deployment_project`); `ValueError` when it is of none."""
    project = deployment_project(deployment)
    if project is None:
        msg = f"worker deployment {deployment!r} is no project's"
        raise ValueError(msg)
    return project_namespace(project)
