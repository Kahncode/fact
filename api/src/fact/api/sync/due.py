"""
Which projects are due for a sync pass (`docs/spec/task-mirror.md`, The sync job), read from `projects` each time.

A project is due once `sync_due_at` passed, or when its last pass never ended (its holder is dead), unless a live pass
holds it or it is quiet (`fact.api.quiet`): that one's due time stays, so it gets a pass once it wakes. A project going
live, and one no pass ever read, goes ahead of the others; among those, the one due the longest.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from fact.api.mirror import to_read
from fact.api.quiet import is_quiet
from fact.api.sync.hold import is_free
from fact.core.enums import ProjectStatus
from fact.core.models import Project
from fact.core.push_models import PushCheck
from fact.core.task_mirror_models import TaskToRead
from sqlalchemy import ColumnElement, and_, case, exists, not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

LATE_AFTER = timedelta(minutes=30)  # past due by more: the service is not passing projects


def is_due(now: datetime) -> ColumnElement[bool]:
    """Match the projects a pass is due for, in a statement on `projects`."""
    cut = Project.sync_holder.is_not(None)  # with `is_free`: its holder died
    return and_(is_free(now), or_(cut, Project.sync_due_at.is_(None), Project.sync_due_at <= now), not_(is_quiet()))


def _is_new() -> ColumnElement[bool]:
    return or_(Project.first_sync_requested_at.is_not(None), Project.sync_started_at.is_(None))


@dataclass(frozen=True)
class Found:
    """What one look found to do."""

    project: bool  # a project is due
    listed: bool  # an issue on the to-read list is (`fact.api.mirror.to_read`)
    push: bool  # a check on people's devices is (`fact.api.push.checks`)


async def look(session: AsyncSession, now: datetime) -> Found:
    """Say in one query whether there is anything to do; it locks and writes nothing."""
    push = exists().where(PushCheck.due_at <= now)
    project = exists(select(Project.id).where(is_due(now)))
    listed = exists(select(TaskToRead.key).where(to_read.due(now)))
    row = (await session.execute(select(project, listed, push))).one()
    return Found(project=bool(row[0]), listed=bool(row[1]), push=bool(row[2]))


@dataclass(frozen=True)
class DueProject:
    name: str
    new: bool  # it goes live, or no pass ever read it


async def due_projects(session: AsyncSession, now: datetime, limit: int) -> list[DueProject]:
    """Return the first `limit` projects due: the new ones, then those due the longest."""
    since = case((Project.sync_holder.is_not(None), Project.sync_started_at), else_=Project.sync_due_at)
    new = _is_new()
    query = (
        select(Project.name, new)
        .where(is_due(now))
        .order_by(case((new, 0), else_=1), since.asc().nulls_first(), Project.id)
        .limit(limit)
    )
    return [DueProject(name, bool(is_new)) for name, is_new in (await session.execute(query)).all()]


async def any_late(session: AsyncSession, now: datetime) -> bool:
    """Say in one query whether a live project is past due by more than `LATE_AFTER` (`fact.api.factory_health`)."""
    late = (Project.sync_due_at < now - LATE_AFTER, Project.status == ProjectStatus.ACTIVE, not_(is_quiet()))
    return bool(await session.scalar(select(exists(select(Project.id).where(*late)))))


async def awake_projects(session: AsyncSession) -> list[str]:
    """Return every project that is not quiet, by registration."""
    return list(await session.scalars(select(Project.name).where(not_(is_quiet())).order_by(Project.id)))
