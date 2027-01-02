"""
Open a project's task source: a `github` source reads the issues through the GitHub App.

Its failures surface as `TaskReadError`.
"""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import httpx
from fact.api.github_errors import reason_of
from fact.api.mirror.repos import link_repos
from fact.api.project_home import HomeError, project_settings
from fact.api.workflow_files import project_workflows
from fact.core.github import GitHubError
from fact.core.project_config import ProjectConfig, load_project_config
from fact.core.settings import Settings, project_path
from fact.core.settings_sections import ProjectRef
from fact.core.tasks import TaskSource, dependency_key, source_for
from fact.core.tasks.issue_trust import Distrust
from fact.core.types import Task
from fact.core.workflow_config import WorkflowConfig, load_workflow_configs
from sqlalchemy.ext.asyncio import AsyncSession


class TaskReadError(RuntimeError):
    """The task source could not be read: GitHub failed on the issues, or the project files could not be read."""


@dataclass(frozen=True)
class TaskCheck:
    """A task as it is on the default branch, with the dependencies that are not done yet and its gate, if any."""

    task: Task
    missing_deps: list[str]
    gated_by: str | None = None  # the nearest ancestor not marked ready
    closed: bool = False  # closed in its source (`TaskSource.is_closed`): no run starts
    waits_on_hidden: bool = False  # waits on a linked issue fact cannot see (`TaskSource.waits_on_hidden`)
    untrusted: Distrust | None = None  # why its text may not reach an agent (`TaskSource.untrusted`): no run starts


@dataclass(frozen=True)
class ProjectTasks:
    """A project's config, its workflow files (`.fact/workflows/<name>.yaml`) and its task source."""

    config: ProjectConfig
    source: TaskSource
    workflows: dict[str, WorkflowConfig] = field(default_factory=dict)


async def project_files(
    settings: Settings, ref: ProjectRef, *, skip_invalid: bool = False
) -> tuple[ProjectConfig, dict[str, WorkflowConfig]]:
    """
    Read the project's config and workflow files, its base's included: from its checkout, else its home on GitHub.

    `skip_invalid`: leave out a workflow file that does not read, for a chat, which runs on the project's current
    version whatever its newest `.fact/` is and is how a person has it fixed.
    """
    path = project_path(ref)
    try:
        if path is None:
            config = await project_settings(settings, ref)
            return config, await project_workflows(settings, ref, config, skip_invalid=skip_invalid)
        config = await asyncio.to_thread(load_project_config, path)
        if config.extends is not None or skip_invalid:
            return config, await project_workflows(settings, ref, config, skip_invalid=skip_invalid)
    except HomeError as exc:
        raise TaskReadError(str(exc)) from exc
    return config, await asyncio.to_thread(load_workflow_configs, path)


@asynccontextmanager
async def project_tasks(
    settings: Settings, session: AsyncSession, ref: ProjectRef
) -> AsyncGenerator[ProjectTasks | None]:
    """
    Open the project's task source; None when its `.fact/project.yaml` names none (internal tasks only).

    The config and workflow files come from the local checkout, else from the home's default branch on GitHub.
    GitHub errors (App not configured, API refusals, network), here or inside the context, raise `TaskReadError`.
    """
    config, workflows = await project_files(settings, ref)
    try:
        source = source_for(config, settings, link_repos=await link_repos(session))
        if source is None:
            yield None
            return
        yield ProjectTasks(config, source, workflows)
    except (GitHubError, httpx.HTTPError) as exc:
        msg = f"cannot read the GitHub issues of project {ref.name}: {reason_of(exc)}"
        raise TaskReadError(msg) from exc


async def check_task(source: TaskSource, key: str, *, trust: bool = True) -> TaskCheck | None:
    """
    Read task `key` with its unfinished dependencies, ancestor not ready, closed state and trust; None for no such task.

    Read afresh on every start, never from the task mirror, which may be older than the issue's close or last edit.
    `trust=False` skips whether its text is trusted (a planning session's start, which a member reviews). A failed
    permission lookup raises (`TaskReadError` through `project_tasks`): nothing is decided, nothing starts.
    """
    task = await source.get(key)
    if task is None:
        return None
    missing = [
        dependency_key(task, d)
        for d in task.depends_on
        if not await source.deps_done(task.model_copy(update={"depends_on": [d]}))
    ]
    gated_by = await source.not_ready_ancestor(task.key)
    hidden = await source.waits_on_hidden(task.key)
    closed = await source.is_closed(task.key)
    untrusted = await source.untrusted(task.key) if trust and not closed else None
    return TaskCheck(
        task=task,
        missing_deps=missing,
        gated_by=gated_by,
        closed=closed,
        waits_on_hidden=hidden,
        untrusted=untrusted,
    )
