"""
The task mirror's rows by key: find one or many, take one out, link runs to theirs, make a minimal one.

Keys are matched case-insensitively. Issues read from GitHub are written by `fact.api.mirror.save`.
"""

from collections.abc import Iterable
from datetime import UTC, datetime

from fact.core.models import Run
from fact.core.task_mirror_models import MirroredTask
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer


async def find(session: AsyncSession, key: str) -> MirroredTask | None:
    """Read one task's row, its body with it."""
    query = select(MirroredTask).where(func.lower(MirroredTask.key) == key.lower())
    return await session.scalar(query.options(undefer(MirroredTask.body)))


async def find_bare(session: AsyncSession, key: str) -> MirroredTask | None:
    """Read one task's row without its body, for a caller that does not use it."""
    return await session.scalar(select(MirroredTask).where(func.lower(MirroredTask.key) == key.lower()))


async def find_many(session: AsyncSession, keys: Iterable[str]) -> dict[str, MirroredTask]:
    """Rows by lower-cased key."""
    lowered = {k.lower() for k in keys}
    if not lowered:
        return {}
    rows = await session.scalars(select(MirroredTask).where(func.lower(MirroredTask.key).in_(lowered)))
    return {r.key.lower(): r for r in rows}


async def mirrored(session: AsyncSession, keys: Iterable[str]) -> dict[str, bool]:
    """Return which of `keys` have a row, lower-cased, and whether it is minimal; the rows themselves are not read."""
    key = func.lower(MirroredTask.key)
    query = select(key, MirroredTask.minimal).where(key.in_(sorted({k.lower() for k in keys})))
    return dict((await session.execute(query)).tuples().all())


async def delete(session: AsyncSession, row: MirroredTask) -> None:
    """
    Remove the row; the database refuses while a run references it.

    `runs.task_id` is a foreign key (`IntegrityError`), enforced: `core/db.py` turns SQLite's `foreign_keys` on.

    For a row the mirror alone has no use for. Work that was done is kept: nothing sets `runs.task_id` to NULL to get
    a row out of the way.
    """
    await session.delete(row)


async def remove(session: AsyncSession, row: MirroredTask, reason: str = "deleted") -> bool:
    """
    Take a task its source no longer has out of the mirror; return False when a run references it and the row stays.

    A row no run references is deleted. One a run references is history: it stays, closed with `reason` (`deleted`, or
    `transferred` once the issue moved to another key), its runs still pointing at it.
    """
    if await session.scalar(select(Run.id).where(Run.task_id == row.id).limit(1)) is None:
        await session.delete(row)
        return True
    now = datetime.now(UTC)
    if (row.state, row.close_reason) != ("closed", reason):
        row.state, row.close_reason, row.closed_at = "closed", reason, now
    row.synced_at = row.relations_synced_at = now  # read: the hydrate phase asks again only once it is due
    row.due_since = None  # a scheduled task's fire is not owed once its file is gone
    return False


async def link_runs(session: AsyncSession, rows: Iterable[MirroredTask]) -> None:
    """Point the runs of the rows' tasks not linked yet at their row, in one statement."""
    keys = sorted({row.key.lower() for row in rows})
    if not keys:
        return
    await session.flush()
    its_row = select(MirroredTask.id).where(func.lower(MirroredTask.key) == func.lower(Run.task_key))
    await session.execute(
        update(Run)
        .where(Run.task_id.is_(None), func.lower(Run.task_key).in_(keys))
        .values(task_id=its_row.scalar_subquery())
        .execution_options(synchronize_session=False)
    )


def aware(value: datetime | None) -> datetime | None:
    """SQLite gives naive datetimes back: read them as UTC."""
    return value.replace(tzinfo=UTC) if value is not None and value.tzinfo is None else value


def minimal_row(key: str) -> MirroredTask:
    """Return a new minimal row for issue `key`, its state not read yet."""
    return MirroredTask(
        key=key,
        repo=key.removeprefix("gh:").split("#")[0],
        minimal=True,
        title="",
        labels=[],
        priority="medium",
        links=[],
        waiting_on=[],
        body=None,  # set, so a new row's is never read back from the database
    )
