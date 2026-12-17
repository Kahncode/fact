"""
Which Temporal namespace a project's runs live in (`docs/spec/project-isolation.md`, Project isolation).

Each project has its own namespace on the factory's one Temporal server, `fact-<project>`, so a runner's Temporal JWT
(`<namespace>:worker`) reaches only the projects whose pools it serves. The factory project (`_factory`: onboarding,
AI edit) and the factory workflow `fire_schedule` stay in the factory's own namespace, `temporal.namespace`.

A run row knows its project (`runs.project_id`), so the run's namespace is never stored: it is `project_namespace` of
that project's name. The API registers a project's namespace when it registers and when it activates the project,
idempotently (`fact.api.temporal_namespaces`); the control worker does too before it serves a project
(`fact.worker.namespaces`), so a dev server and an emptied Temporal get them back. The Temporal Schedules of scheduled
tasks start `fire_schedule`, so they stay in the factory's namespace; the run a fire starts is in its project's.
"""

from collections.abc import Iterable

from fact.core.activity_contract import WORKFLOW_QUEUE_PREFIX
from fact.core.factory_project import is_factory
from fact.core.settings_sections import TemporalSettings

PROJECT_PREFIX = "fact-"  # a project's namespace: the prefix and its name (`fact.core.factory_project.PROJECT_NAME`)


def project_namespace(temporal: TemporalSettings, project: str) -> str:
    """Return the namespace of `project`'s runs: the factory's own for `_factory`, else `fact-<project>`."""
    return temporal.namespace if is_factory(project) else f"{PROJECT_PREFIX}{project}"


def namespaces(temporal: TemporalSettings, projects: Iterable[str]) -> list[str]:
    """Return the namespaces of `projects`, each once, sorted."""
    return sorted({project_namespace(temporal, project) for project in projects})


def deployment_namespace(temporal: TemporalSettings, deployment: str) -> str:
    """Return the namespace of a project's worker deployment, named by its workflow queue (`wf-<project>`)."""
    return project_namespace(temporal, deployment.removeprefix(WORKFLOW_QUEUE_PREFIX))
