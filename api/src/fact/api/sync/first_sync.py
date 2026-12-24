"""
A project's first sync: its request, kept on the project, and when it is done (`docs/spec/task-mirror.md`).

Going live makes the project's first pass due at once, ahead of every other project's, in the transaction that makes it
active (`go_live`); when its tasks are GitHub issues, the same transaction requests its first sync, which that pass
serves (`fact.api.sync.first_sync_run`). The request is cleared once the project's task repository was read whole
(`read_whole`): its changes to the end, its crawl lap done (or the crawl off) and every row of it hydrated, none of them
under the rate floor. A failure, or the rate floor, leaves the request and makes the project due again after
`task_sync.first_sync_retry_seconds`, doubled at each failure, at most `task_sync.first_sync_retry_max_seconds`. It is
kept on the project, so it survives a restart.
"""

from datetime import datetime, timedelta

from fact.api.sync.changes import Changes
from fact.api.sync.crawl import Crawled
from fact.api.sync.hydrate import Hydrated
from fact.core.logging import get_logger
from fact.core.models import Project
from fact.core.project_config import ProjectConfig
from fact.core.settings_sections import TaskSyncSettings
from fact.core.task_mirror_models import TaskCursor
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


def go_live(project: Project, config: ProjectConfig, now: datetime) -> None:
    """Make the project's first pass due now, with its first sync when its tasks are GitHub issues."""
    project.sync_due_at, project.sync_started_at = now, None
    project.task_repo = config.task_source.repo if config.task_source is not None else ""
    if config.task_source is not None:
        project.first_sync_requested_at, project.first_sync_failures = now, 0


def read_whole(  # noqa: PLR0913 - what each phase did with the repository
    repo: str,
    changes: Changes,
    crawled: Crawled,
    hydrated: Hydrated,
    cursor: TaskCursor | None,
    *,
    crawl_on: bool,
) -> bool:
    """Whether the phases read `repo` whole: changes to the end, its crawl lap done and its rows hydrated."""
    if not changes.finished or changes.skipped:
        return False
    if crawl_on and (crawled.skipped or cursor is None or cursor.crawl_done_at is None):
        return False
    if cursor is not None and cursor.crawl_page is not None:  # a lap going on
        return False
    return hydrated.finished and repo.lower() not in {r.lower() for r in hydrated.skipped}


async def done(session: AsyncSession, name: str) -> None:
    """Clear the first sync request of the project, and commit; open pages are told (a project's hint)."""
    project = await session.scalar(select(Project).where(Project.name == name))
    if project is None or project.first_sync_requested_at is None:
        return
    project.first_sync_requested_at, project.first_sync_failures = None, 0
    await session.commit()
    log.info("task_sync_first_sync_done", project=name)


async def failed(
    session: AsyncSession, name: str, settings: TaskSyncSettings, now: datetime, why: str
) -> datetime | None:
    """
    Leave the request of `name`, counting the failure, and commit; return when to try it again, later at each failure.

    None when no first sync is asked for.
    """
    project = await session.scalar(select(Project).where(Project.name == name))
    if project is None or project.first_sync_requested_at is None:
        return None
    project.first_sync_failures += 1
    failures = project.first_sync_failures
    delay = settings.first_sync_retry_seconds * 2 ** min(failures - 1, 30)
    retry_at = now + timedelta(seconds=min(delay, settings.first_sync_retry_max_seconds))
    await session.commit()
    log.warning(
        "task_sync_first_sync_failed", project=name, failures=failures, retry_at=retry_at.isoformat(), error=why
    )
    return retry_at
