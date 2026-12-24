"""
A project's first sync: its request, kept on the project, and when it is done (`docs/spec/task-mirror.md`).

Going live records on a project whose tasks are GitHub issues, in the transaction that makes it active, that its first
sync is requested (`request`). The sync service serves the requests one project at a time (`first_sync_run`), the
oldest first, each once its retry time came; a full pass reads such a project too, unless its first sync is running.
Either clears the request once it read the project's task repository whole (`read_whole`): its changes to the end, its
crawl lap done (or the crawl off) and every row of it hydrated, none of them under the rate floor. A failure, or the
rate floor, leaves the request and sets when it is tried again: `task_sync.first_sync_retry_seconds`, doubled at each
failure, at most `task_sync.first_sync_retry_max_seconds`. It is kept on the project, so it survives a restart.
"""

from datetime import datetime, timedelta

from fact.api.mirror.repos import SyncedRepos
from fact.api.quiet import is_quiet
from fact.api.sync.changes import Changes
from fact.api.sync.crawl import Crawled
from fact.api.sync.hydrate import Hydrated
from fact.core.enums import ProjectStatus
from fact.core.logging import get_logger
from fact.core.models import Project
from fact.core.project_config import ProjectConfig
from fact.core.settings_sections import TaskSyncSettings
from fact.core.task_mirror_models import TaskCursor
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


def read_whole(  # noqa: PLR0913 - what each phase did with the repository
    repo: str,
    changes: Changes | None,
    crawled: Crawled | None,
    hydrated: Hydrated | None,
    cursor: TaskCursor | None,
    *,
    crawl_on: bool,
) -> bool:
    """Whether the phases read `repo` whole: changes to the end, its crawl lap done and its rows hydrated."""
    if changes is None or not changes.finished or changes.skipped:
        return False
    if crawl_on and (crawled is None or crawled.skipped or cursor is None or cursor.crawl_done_at is None):
        return False
    if cursor is not None and cursor.crawl_page is not None:  # a lap going on
        return False
    return hydrated is not None and hydrated.finished and repo.lower() not in {r.lower() for r in hydrated.skipped}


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
    project.first_sync_retry_at = now + timedelta(seconds=min(delay, settings.first_sync_retry_max_seconds))
    await session.commit()
    log.warning(
        "task_sync_first_sync_failed",
        project=name,
        failures=project.first_sync_failures,
        retry_at=project.first_sync_retry_at.isoformat(),
        error=why,
    )


async def clear_read(  # noqa: PLR0913 - what the full pass did
    session: AsyncSession,
    synced: SyncedRepos,
    changes: list[Changes],
    crawled: list[Crawled],
    hydrated: Hydrated | None,
    *,
    crawl_on: bool,
) -> list[str]:
    """Clear the request of every project the full pass read whole; return their names."""
    query = select(Project.name).where(Project.first_sync_requested_at.is_not(None))
    asked = set(await session.scalars(query))
    names = []
    for repo, project in synced.github.values():
        if project not in asked or project in synced.unreadable:
            continue
        found = next((c for c in changes if c.repo == repo), None)
        lap = next((c for c in crawled if c.repo == repo), None)
        if read_whole(repo, found, lap, hydrated, await session.get(TaskCursor, repo), crawl_on=crawl_on):
            names.append(project)
    await done(session, names)
    return names
