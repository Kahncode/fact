"""A `files` task source in the mirror: read whole each pass, as on `origin/<default branch>`; tasks gone leave it."""

from datetime import UTC, datetime

from fact.api.mirror.store import delete, link_runs
from fact.api.task_ref import TaskReadError, project_tasks
from fact.core.logging import get_logger
from fact.core.models import MirroredTask
from fact.core.project_config import ConfigError
from fact.core.settings import ProjectRef, Settings
from fact.core.tasks import FileTaskSource, ReadyItem, dependency_key
from fact.core.tasks.base import FILE_PREFIX
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


def _fill(row: MirroredTask, item: ReadyItem, project: str, now: datetime) -> None:
    task = item.task
    row.project, row.minimal, row.title, row.state, row.close_reason = project, False, task.title, "open", None
    row.priority, row.work_type, row.body = task.priority, task.type, task.body
    row.depends_on = [dependency_key(task, d) for d in task.depends_on]
    row.waiting_on = list(item.waiting_on)  # the source's own reading of its dependencies
    row.depth = item.depth
    row.synced_at = row.relations_synced_at = now


async def read_files(session: AsyncSession, settings: Settings, ref: ProjectRef) -> int:
    """Mirror the project's ready file tasks (waiting ones too); return how many. An unreadable source changes nothing."""
    try:
        async with project_tasks(settings, ref) as tasks:
            source = tasks.source if tasks else None
            items = await source.ready_items() if isinstance(source, FileTaskSource) else None
    except (ConfigError, TaskReadError) as exc:
        log.warning("task_sync_files_skipped", project=ref.name, error=str(exc))
        return 0
    if items is None:
        return 0
    query = select(MirroredTask).where(MirroredTask.project == ref.name, MirroredTask.key.startswith(FILE_PREFIX))
    existing = {r.key.lower(): r for r in await session.scalars(query)}
    now = datetime.now(UTC)
    for item in items:
        row = existing.pop(item.task.key.lower(), None)
        if row is None:
            row = MirroredTask(key=item.task.key, labels=[], sub_issues=[], blockers=[], effective_priority="medium")
            session.add(row)
        _fill(row, item, ref.name, now)
        await link_runs(session, row)
    for gone in existing.values():  # done, planned again, or deleted
        await delete(session, gone)
    return len(items)
