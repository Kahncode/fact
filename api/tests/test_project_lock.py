"""`ProjectLease`: a call that finds the project held is never lost, and a holder that outran its lease knows it."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from fact.api.project_lock import ProjectLease
from fact.core.scheduler_models import ProjectLock
from fastapi import FastAPI
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

PROJECT = "acme"

pytestmark = pytest.mark.usefixtures("sqlite_only")  # the lease row; Postgres's advisory lock: test_project_advisory.py


class _ReleaseOnRollback:
    """A session factory whose first rollback (the insert hit the holder's row) lets the holder go right then."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession], meanwhile: Callable[[], object]) -> None:
        self._sessions, self._meanwhile, self._done = sessions, meanwhile, False

    def __call__(self) -> AsyncSession:
        session = self._sessions()
        rollback = session.rollback

        async def then_release() -> None:
            await rollback()
            if not self._done:
                self._done = True
                await self._meanwhile()  # type: ignore[misc]

        session.rollback = then_release  # type: ignore[method-assign]
        return session


async def _row(sessions: async_sessionmaker[AsyncSession]) -> ProjectLock | None:
    async with sessions() as session:
        return (await session.execute(select(ProjectLock).where(ProjectLock.project == PROJECT))).scalar_one_or_none()


async def test_a_release_between_the_insert_and_again_does_not_lose_the_call(app: FastAPI) -> None:
    sessions = app.state.sessions
    holder = ProjectLease(sessions, PROJECT)
    assert await holder.acquire()

    caller = ProjectLease(_ReleaseOnRollback(sessions, holder.release), PROJECT)  # type: ignore[arg-type]

    assert await caller.acquire()  # `again` found no row: it took the free project instead of returning BUSY
    row = await _row(sessions)
    assert row is not None
    assert row.holder == caller.holder


async def test_renew_keeps_the_lease_until_another_call_takes_it_once_expired(app: FastAPI) -> None:
    sessions = app.state.sessions
    first = ProjectLease(sessions, PROJECT)
    assert await first.acquire()
    assert await first.renew()

    async with sessions() as session:  # `first` outran its lease
        past = datetime.now(UTC) - timedelta(seconds=1)
        await session.execute(update(ProjectLock).where(ProjectLock.project == PROJECT).values(expires_at=past))
        await session.commit()
    second = ProjectLease(sessions, PROJECT)
    assert await second.acquire()

    assert not await first.renew()  # not ours any more
    row = await _row(sessions)
    assert row is not None
    assert row.holder == second.holder
