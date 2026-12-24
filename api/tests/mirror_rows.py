"""The whole task mirror, read at once for a test to look at: fact itself never reads it so."""

from fact.api.mirror.compute import Rows
from fact.api.mirror.derived import refresh
from fact.api.mirror.links import load_links
from fact.core.task_mirror_models import MirroredTask
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def load(session: AsyncSession) -> Rows:
    """Return every row, its links read, by lower-cased key."""
    rows = {r.key.lower(): r for r in await session.scalars(select(MirroredTask))}
    await load_links(session, rows.values())
    return rows


async def settle_all(session: AsyncSession) -> Rows:
    """Compute what blocks every row a test just added, as the saves that would have written them do."""
    await session.flush()
    return await refresh(session, await load(session))
