"""
The fires a paused project's scheduled tasks missed (`docs/spec/scheduling.md`, Pausing a project).

Its Temporal Schedules are paused with it (`fact.api.schedule_firing`), so no fire says a task became due meanwhile. A
resume works it out from each task's cron: one that would have fired since the pause becomes due once, however many
fires it missed. A run started by hand since then consumed the fires before it, as it does those of any due task.
"""

from datetime import datetime

from fact.api.schedule_switch import is_off
from fact.core.enums import RunStatus
from fact.core.models import Project, Run
from fact.core.schedule_config import next_fire
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks.base import INTERNAL_PREFIX
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession


async def _last_runs(session: AsyncSession, project: Project, since: datetime) -> dict[str, datetime]:
    """Return when each task's last run since the pause was made, by lower-cased key; one that never started is none."""
    key = func.lower(Run.task_key)
    ran = or_(Run.started_at.is_not(None), Run.status != RunStatus.FINISHED)
    query = select(key, func.max(Run.created_at)).where(Run.project_id == project.id, Run.created_at > since, ran)
    return {str(task): made for task, made in await session.execute(query.group_by(key))}


async def mark_missed(session: AsyncSession, project: Project, now: datetime) -> None:
    """Make due each of the paused project's scheduled tasks whose cron fired since the pause; the caller commits."""
    since = project.paused_at
    if since is None:
        return
    query = select(MirroredTask).where(
        MirroredTask.project == project.name,
        MirroredTask.key.startswith(INTERNAL_PREFIX),
        MirroredTask.cron.is_not(None),
        MirroredTask.due_since.is_(None),
        or_(MirroredTask.state.is_(None), MirroredTask.state != "closed"),
    )
    ran = await _last_runs(session, project, since)
    for row in await session.scalars(query):
        if row.cron is None or is_off(row):
            continue
        # a fire before any of these is not owed: the task did not exist, a run consumed it, or it was off and ignored it
        not_before = (row.created_at, row.switched_on_at, ran.get(row.key.lower()))
        missed = next_fire(row.cron, max(since, *(moment for moment in not_before if moment is not None)))
        if missed <= now:
            row.due_since = missed
