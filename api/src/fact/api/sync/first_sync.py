"""
A project's first sync: its request, kept on the project, and when it is done (`docs/spec/task-mirror.md`).

Going live records on a project whose tasks are GitHub issues, in the transaction that makes it active, that its first
sync is requested (`request`). The sync service serves the requests one project at a time (`first_sync_run`), the
oldest first, each once its retry time came, and clears a request once it read the project's task repository whole: its
open tasks compared, then what changed meanwhile read. A failure, or the rate floor, leaves the request and sets when it is tried again: `task_sync.first_sync_retry_seconds`, doubled at each
failure, at most `task_sync.first_sync_retry_max_seconds`. It is kept on the project, so it survives a restart.
"""

from datetime import datetime, timedelta

from fact.api.quiet import is_quiet
from fact.core.enums import ProjectStatus
from fact.core.logging import get_logger
from fact.core.models import Project
from fact.core.project_config import ProjectConfig
from fact.core.settings_sections import TaskSyncSettings
from sqlalchemy import not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


def request(project: Project, config: ProjectConfig, now: datetime) -> None:
    """Ask for the project's first sync when its tasks are GitHub issues; fact's own tasks have none."""
    if config.task_source is not None:
        project.first_sync_requested_at = now
        project.first_sync_failures, project.first_sync_retry_at = 0, None


async def next_due(session: AsyncSession, now: datetime) -> Project | None:
    """Return the active project, not a quiet one, whose first sync was asked first and is due now; None when none is."""
    query = (
        select(Project)
        .where(Project.status == ProjectStatus.ACTIVE, Project.first_sync_requested_at.is_not(None), not_(is_quiet()))
        .where(or_(Project.first_sync_retry_at.is_(None), Project.first_sync_retry_at <= now))
        .order_by(Project.first_sync_requested_at, Project.id)
        .limit(1)
    )
    return await session.scalar(query)


async def done(session: AsyncSession, names: list[str]) -> None:
    """Clear the first sync request of the projects `names`, and commit; open pages are told (a project's hint)."""
    if not names:
        return
    for project in await session.scalars(select(Project).where(Project.name.in_(names))):
        project.first_sync_requested_at, project.first_sync_failures, project.first_sync_retry_at = None, 0, None
    await session.commit()
    log.info("task_sync_first_sync_done", projects=sorted(names))


async def failed(session: AsyncSession, name: str, settings: TaskSyncSettings, now: datetime, why: str) -> None:
    """Leave the request of `name` and try it again after a delay that grows with each failure, and commit."""
    project = await session.scalar(select(Project).where(Project.name == name))
    if project is None or project.first_sync_requested_at is None:
        return
    project.first_sync_failures += 1
    delay = settings.first_sync_retry_seconds * 2 ** min(project.first_sync_failures - 1, 30)
    retry_at = now + timedelta(seconds=min(delay, settings.first_sync_retry_max_seconds))
    project.first_sync_retry_at = retry_at
    await session.commit()
    log.warning(
        "task_sync_first_sync_failed",
        project=name,
        failures=project.first_sync_failures,
        retry_at=retry_at.isoformat(),
        error=why,
    )
