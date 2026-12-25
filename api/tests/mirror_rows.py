"""The whole task mirror, read at once for a test to look at: fact itself never reads it so."""

from datetime import UTC, datetime

from fact.api.mirror.compute import Rows
from fact.api.mirror.derived import refresh
from fact.api.mirror.links import load_links
from fact.core.task_mirror_models import MirroredTask, TaskCursor, TaskToRead
from fastapi import FastAPI
from mirror_github import START as GITHUB_START
from sqlalchemy import select, update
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


async def set_cursor(app: FastAPI, **values: object) -> None:
    """Set the place of the sync in every task repository, such as `since` before the fake GitHub's first change."""
    async with app.state.sessions() as session:
        await session.execute(update(TaskCursor).values(**values))
        await session.commit()


async def changed_since(app: FastAPI, when: datetime = GITHUB_START) -> None:
    """Have the next pass list what changed at GitHub since `when`: by default everything the fake GitHub did."""
    await set_cursor(app, since=when, etag=None)


async def ask_comparison(app: FastAPI) -> None:
    """Have the next pass compare every task repository, as an admin asking for it does."""
    await set_cursor(app, compare_started_at=datetime.now(UTC), compare_after=None, compare_created_after=None)


async def to_read(app: FastAPI) -> set[str]:
    """Return the keys on the to-read list, lower-cased."""
    async with app.state.sessions() as session:
        return set(await session.scalars(select(TaskToRead.key)))
