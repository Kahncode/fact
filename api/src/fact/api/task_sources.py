"""
The task source a task key names.

An internal task's (`fact:<project>/<name>`) is the mirror's own rows, any other the source its project's
`.fact/project.yaml` declares (`fact.api.task_ref.project_tasks`).
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fact.api.mirror_writes.internal import internal_source
from fact.api.task_ref import project_tasks
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.core.tasks import TaskSource, is_internal
from sqlalchemy.ext.asyncio import AsyncSession


@asynccontextmanager
async def key_source(
    settings: Settings, session: AsyncSession, ref: ProjectRef, key: str
) -> AsyncGenerator[TaskSource | None]:
    """
    Open the source of task `key` of project `ref`; None when the project names no task source.

    An internal task's writes go to `session`, which the caller commits. Raises as `project_tasks` does.
    """
    if is_internal(key):
        yield internal_source(session)
        return
    async with project_tasks(settings, session, ref) as tasks:
        yield tasks.source if tasks is not None else None
