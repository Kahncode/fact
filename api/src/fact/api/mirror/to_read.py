"""
The to-read list (`tasks_to_read`): the issues to read again from the tracker, one row each, kept in the database.

Whoever learns that an issue may have changed adds its key, in the transaction that records how it learnt it: a webhook
(`fact.api.webhooks.issues`), the sync's changes phase and its comparison, a save naming an issue never read. Nothing
is taken as the task's state but what `fact.api.sync.read_list` then reads. An issue leaves the list with the save of
what was read of it, unless it was added again meanwhile (its `mark` differs): it stays, and is read again.

A failed read stays, tried again after `RETRY`, doubled at each failure, at most `RETRY_MAX`; adding the issue again
makes it due at once. One that failed `ALONE_AFTER` times is read alone, so it holds no other back.

Every statement takes the rows in the order of their keys: a webhook and a reader never wait for each other in a circle.
"""

import uuid
from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from fact.core.model_columns import utcnow
from fact.core.task_mirror_models import TaskToRead
from fact.core.tasks import parse_key
from sqlalchemy import ColumnElement, and_, delete, or_, select, tuple_, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

RETRY, RETRY_MAX = timedelta(seconds=30), timedelta(hours=1)
ALONE_AFTER = 3
CHUNK = 1000  # rows per statement: one takes at most 32,767 parameters


@dataclass(frozen=True)
class Listed:
    """An issue on the list, as a reader took it."""

    key: str  # lower-cased
    mark: str
    failures: int
    by_comparison: bool


async def add(session: AsyncSession, keys: Iterable[str], *, by_comparison: bool = False) -> None:
    """Put the issues `keys` on the list, one there already marked as added again; the caller commits."""
    mark, now = uuid.uuid4().hex, utcnow()
    rows = [
        {"key": key, "repo": repo.lower(), "mark": mark, "by_comparison": by_comparison, "added_at": now}
        for key in sorted({k.lower() for k in keys})
        if (repo := parse_key(key).repo) is not None
    ]
    insert = postgresql.insert if session.get_bind().dialect.name == "postgresql" else sqlite.insert
    for start in range(0, len(rows), CHUNK):
        statement = insert(TaskToRead).values(rows[start : start + CHUNK])
        again = {
            "mark": statement.excluded.mark,
            "read_after": None,
            "by_comparison": and_(TaskToRead.by_comparison, statement.excluded.by_comparison),
        }
        await session.execute(statement.on_conflict_do_update(index_elements=[TaskToRead.key], set_=again))


def due(now: datetime) -> ColumnElement[bool]:
    """Match the issues to read now, in a statement on `tasks_to_read`."""
    return or_(TaskToRead.read_after.is_(None), TaskToRead.read_after <= now)


async def due_repos(session: AsyncSession, now: datetime) -> list[str]:
    """Return the repositories, lower-cased, with an issue to read now."""
    return list(await session.scalars(select(TaskToRead.repo).where(due(now)).distinct().order_by(TaskToRead.repo)))


async def is_due(session: AsyncSession, repo: str, now: datetime) -> bool:
    """Whether `repo` has an issue to read now."""
    query = select(TaskToRead.key).where(TaskToRead.repo == repo.lower(), due(now)).limit(1)
    return await session.scalar(query) is not None


async def still_listed(session: AsyncSession, keys: Collection[str]) -> set[str]:
    """Return those of `keys`, lower-cased, that are on the list: not read since they were added."""
    wanted, found = sorted({key.lower() for key in keys}), set[str]()
    for start in range(0, len(wanted), CHUNK):
        found |= set(
            await session.scalars(select(TaskToRead.key).where(TaskToRead.key.in_(wanted[start : start + CHUNK])))
        )
    return found


async def take(session: AsyncSession, repo: str, now: datetime, limit: int) -> list[Listed]:
    """Return the next issues of `repo` to read, the oldest first; they stay on the list until `take_off`."""
    query = (
        select(TaskToRead.key, TaskToRead.mark, TaskToRead.failures, TaskToRead.by_comparison)
        .where(TaskToRead.repo == repo.lower(), due(now))
        .order_by(TaskToRead.added_at, TaskToRead.key)
        .limit(limit)
    )
    listed = [Listed(*row) for row in await session.execute(query)]
    together = [item for item in listed if item.failures < ALONE_AFTER]
    return together or listed[:1]


async def _as_taken(session: AsyncSession, items: Collection[Listed]) -> ColumnElement[bool]:
    """Match those of `items` not added again since they were taken, their rows locked in order until the commit."""
    keys = [item.key for item in items]
    locked = select(TaskToRead.key).where(TaskToRead.key.in_(keys)).order_by(TaskToRead.key).with_for_update()
    await session.execute(locked)
    return tuple_(TaskToRead.key, TaskToRead.mark).in_([(item.key, item.mark) for item in items])


async def take_off(session: AsyncSession, items: Collection[Listed]) -> None:
    """Take the issues read off the list, but those added again since they were taken; the caller commits."""
    if items:
        gone = delete(TaskToRead).where(await _as_taken(session, items))
        await session.execute(gone.execution_options(synchronize_session=False))


async def put_off(session: AsyncSession, items: Collection[Listed], now: datetime) -> None:
    """Keep the issues whose read failed on the list for later; the caller commits. One added again is due already."""
    by_failures: dict[int, list[Listed]] = defaultdict(list)
    for item in items:
        by_failures[item.failures].append(item)
    for failures, failed in sorted(by_failures.items()):
        delay = min(RETRY * 2 ** min(failures, 10), RETRY_MAX)
        later = update(TaskToRead).where(await _as_taken(session, failed))
        values = {"failures": failures + 1, "read_after": now + delay}
        await session.execute(later.values(values).execution_options(synchronize_session=False))
