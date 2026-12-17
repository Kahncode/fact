"""
The database lock that serializes `start_next` per runner pool: a lease row in `pool_locks`, safe across processes.

The API and the task sync pass are separate processes sharing one database, so an `asyncio.Lock` would not do.
`acquire` inserts the pool's row (the primary key makes a second insert fail) or takes over one whose holder died
(`expires_at` passed). A call that finds the pool held sets `again` and returns at once: the holder sees it in
`release`, which deletes the row only while `again` is unset, and runs once more for the caller it turned away, so no
event is lost; one whose `again` lands on no row (the holder let go in between) tries again from the insert. The holder
`renew`s the lease before each slot grant, re-read and start, so a long `start_next` keeps it. Each statement commits on its own:
no transaction stays open while `start_next` waits on GitHub or Temporal (SQLite has one writer at a time).

That is the SQLite lease. On Postgres `pool_lease` hands out an `AdvisoryLease` instead (`fact.api.pool_advisory`,
`docs/spec/hosting.md`): a transaction-level advisory lock keyed by the pool, with the same `again`.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Protocol

from fact.api.pool_advisory import AdvisoryLease
from fact.core.scheduler_models import PoolLock
from sqlalchemy import delete, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

LEASE = timedelta(minutes=5)  # longer than one step of `start_next` (a grant, a re-read, a start), renewed before each


class Lease(Protocol):
    """What `start_next` holds for its pool: `PoolLease` on SQLite, `AdvisoryLease` on Postgres."""

    async def acquire(self) -> bool: ...
    async def renew(self) -> bool: ...
    async def release(self) -> bool: ...
    async def drop(self) -> None: ...


def pool_lease(sessions: async_sessionmaker[AsyncSession], pool: str) -> Lease:
    """Return the lease that serializes `start_next` for `pool` on the database `sessions` reach."""
    if sessions.kw["bind"].dialect.name == "postgresql":
        return AdvisoryLease(sessions, pool)
    return PoolLease(sessions, pool)


class PoolLease:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], pool: str) -> None:
        self._sessions, self.pool, self.holder = sessions, pool, uuid.uuid4().hex

    async def acquire(self) -> bool:
        """Take the pool's lease; False when another call holds it (which then runs once more)."""
        while True:
            now = datetime.now(UTC)
            async with self._sessions() as session:
                session.add(PoolLock(pool=self.pool, holder=self.holder, expires_at=now + LEASE, again=False))
                try:
                    await session.commit()
                except IntegrityError:
                    await session.rollback()
                else:
                    return True
                taken = await session.execute(
                    update(PoolLock)
                    .where(PoolLock.pool == self.pool, PoolLock.expires_at < now)
                    .values(holder=self.holder, expires_at=now + LEASE, again=False)
                )
                if taken.rowcount == 1:  # type: ignore[attr-defined]
                    await session.commit()
                    return True
                asked = await session.execute(update(PoolLock).where(PoolLock.pool == self.pool).values(again=True))
                await session.commit()
                if asked.rowcount == 1:  # type: ignore[attr-defined]
                    return False
                # the holder let go between the insert and the update: no one would run for this call

    async def renew(self) -> bool:
        """Push the lease's expiry out again; False when it is not ours any more (it expired and was taken)."""
        async with self._sessions() as session:
            renewed = await session.execute(
                update(PoolLock)
                .where(PoolLock.pool == self.pool, PoolLock.holder == self.holder)
                .values(expires_at=datetime.now(UTC) + LEASE)
            )
            await session.commit()
            return renewed.rowcount == 1  # type: ignore[attr-defined]

    async def release(self) -> bool:
        """Let the lease go; False, keeping it, when a call came meanwhile: run once more, then release again."""
        async with self._sessions() as session:
            gone = await session.execute(
                delete(PoolLock).where(PoolLock.pool == self.pool, PoolLock.holder == self.holder, ~PoolLock.again)
            )
            if gone.rowcount == 1:  # type: ignore[attr-defined]
                await session.commit()
                return True
            renewed = await session.execute(
                update(PoolLock)
                .where(PoolLock.pool == self.pool, PoolLock.holder == self.holder)
                .values(again=False, expires_at=datetime.now(UTC) + LEASE)
            )
            await session.commit()
            return renewed.rowcount != 1  # type: ignore[attr-defined]  # not ours any more: nothing to do

    async def drop(self) -> None:
        """Let the lease go whatever `again` says (the holder failed)."""
        async with self._sessions() as session:
            await session.execute(delete(PoolLock).where(PoolLock.pool == self.pool, PoolLock.holder == self.holder))
            await session.commit()
