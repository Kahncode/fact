"""
The lock that makes a start's check for an active run and its insert one step (`fact.api.run_start_rows`).

It lasts until the caller's transaction ends, on both databases, so nothing is left to free when a process dies. Take it
first in a transaction, read what it guards after it, and commit or roll back before any call to GitHub or Temporal.
"""

from fact.api.project_advisory import advisory_key
from fact.core.models import Run
from sqlalchemy import false, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

_KEY_NAMESPACE = "fact.start_task.task:"


async def lock_task_start(session: AsyncSession, project_id: int, task_key: str) -> None:
    """Wait for any other start of the project's task to commit, then hold the others off until this transaction ends."""
    if session.get_bind().dialect.name == "sqlite":
        await take_write_lock(session)
        return
    key = advisory_key(f"{_KEY_NAMESPACE}{project_id}:{task_key}")
    await session.execute(select(func.pg_advisory_xact_lock(key)))


async def take_write_lock(session: AsyncSession) -> None:
    """Take SQLite's one write lock, with an update of no row: it has no lock of a row or a key."""
    nothing = update(Run).where(false()).values(status=Run.status)
    await session.execute(nothing.execution_options(synchronize_session=False))
