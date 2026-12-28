"""
Write to a task's row the labels GitHub just took, when the read that follows the write failed.

A person's label change is written on the issue, then the issue is hydrated into the mirror (`fact.api.mirror_writes.refresh`).
A task's page reads the mirror, so a hydrate that failed left the change saved and the page showing the old value. The
row then takes the change itself, and the issue goes on the to-read list (`fact.api.mirror.to_read`) for all the rest.
"""

from collections.abc import Collection

from fact.api.filed_notifications import is_triaged, task_triaged
from fact.api.mirror import to_read
from fact.api.mirror.conflicts import committed
from fact.api.mirror.derived import refresh
from fact.api.mirror.store import find_bare
from fact.core.model_columns import utcnow
from fact.core.tasks.github_fields import priority, work_type
from sqlalchemy.ext.asyncio import AsyncSession


async def write_labels(session: AsyncSession, key: str, add: Collection[str], remove: Collection[str]) -> None:
    """Add and remove the labels on the row of issue `key`, with what they move on other tasks, and commit."""

    async def write() -> None:
        await to_read.add(session, [key])
        row = await find_bare(session, key)
        if row is None or row.minimal:
            return
        was_triaged = is_triaged(row)
        gone = {name.lower() for name in [*remove, *add]}
        row.labels = [*(name for name in row.labels if name.lower() not in gone), *add]
        row.priority, row.work_type = priority(row.labels), work_type(row.labels)
        row.synced_at = utcnow()  # a read asked for before this write is older: it is not saved over it
        if is_triaged(row) and not was_triaged:
            await task_triaged(session, row.key)
        await refresh(session, [key])

    await committed(session, write)
