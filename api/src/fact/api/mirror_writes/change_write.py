"""
Write to a task's row what GitHub just took, when the read that follows the write failed.

A person's action on a task (its labels, its release, its closing) is written on the issue, then the issue is hydrated
into the mirror (`fact.api.write_through`). A task's page reads the mirror, so a hydrate that failed left the change
saved and the page showing the old state. The row then takes the change itself, and the issue goes on the to-read list
(`fact.api.mirror.to_read`) for all the rest.
"""

from collections.abc import Collection

from fact.api.filed_notifications import is_triaged, task_triaged
from fact.api.held_notifications import is_held
from fact.api.mirror import to_read
from fact.api.mirror.conflicts import committed
from fact.api.mirror.derived import refresh
from fact.api.mirror.store import find_bare
from fact.api.notification_resolve import task_released
from fact.core.model_columns import utcnow
from fact.core.tasks.github_fields import priority, work_type
from sqlalchemy.ext.asyncio import AsyncSession


async def write_change(
    session: AsyncSession, key: str, *, add: Collection[str], remove: Collection[str], closed: str | None
) -> None:
    """
    Write the change to the row of issue `key`, with what it moves on other rows and notifications, and commit.

    `add` and `remove` are labels; `closed` (`completed`, `not_planned`) closes the row. With no change at all, the issue
    only goes on the to-read list.
    """

    async def write() -> None:
        await to_read.add(session, [key])
        row = await find_bare(session, key) if add or remove or closed else None
        if row is None or row.minimal:
            return
        was_held, was_triaged = is_held(row), is_triaged(row)
        gone = {name.lower() for name in [*remove, *add]}
        row.labels = [*(name for name in row.labels if name.lower() not in gone), *add]
        row.priority, row.work_type = priority(row.labels), work_type(row.labels)
        if closed:
            row.close(closed, utcnow())
        row.synced_at = utcnow()  # a read asked for before this write is older: it is not saved over it
        if is_triaged(row) and not was_triaged:
            await task_triaged(session, row.key)
        if was_held and not is_held(row):
            await task_released(session, row.key)
        await refresh(session, [key])

    await committed(session, write)
