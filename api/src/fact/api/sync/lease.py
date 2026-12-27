"""
The task sync's leases in the database (`sync_leases`): one reader of a repository's to-read list at a time.

The API's processes and the sync service read the same list (`fact.api.sync.read_list`), so an `asyncio.Lock` would not
do. A project's pass is held on its own row instead (`fact.api.sync.hold`). A
holder takes the lease's row in one `UPDATE ... WHERE` it is free or its `expires_at` passed: Postgres re-checks the
`WHERE` on the row a concurrent taker committed, and SQLite has one writer at a time, so two never both take it. The
holder renews it while it works (`held`, `fact.api.sync.renewal`); a holder that stops renewing is dead after `TTL`, and
the next taker takes it over. A release frees the row and keeps it.

Each statement commits on its own, in a session of its own: no transaction stays open while a pass waits on GitHub.
"""

from contextlib import AbstractAsyncContextManager

from fact.api.sync.renewal import TTL, Clock, now_utc, renewed
from fact.core.db import changed_rows
from fact.core.task_mirror_models import SyncLease
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


class Lease:
    """One lease (`name`) as `holder` holds it."""

    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], name: str, holder: str, clock: Clock = now_utc
    ) -> None:
        self._sessions, self.name, self.holder, self._clock = sessions, name, holder, clock

    async def _row(self, session: AsyncSession) -> None:
        """Insert the lease's row once; a concurrent insert of it is fine."""
        if await session.get(SyncLease, self.name) is not None:
            return
        session.add(SyncLease(name=self.name))
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()

    async def acquire(self, subject: str) -> bool:
        """Take the lease to read the repository `subject` if it is free, ours or its holder is dead; whether it is ours."""
        now = self._clock()
        async with self._sessions() as session:
            await self._row(session)
            taken = await changed_rows(
                session,
                update(SyncLease)
                .where(SyncLease.name == self.name)
                .where(or_(SyncLease.holder.is_(None), SyncLease.expires_at < now, SyncLease.holder == self.holder))
                .values(holder=self.holder, expires_at=now + TTL, subject=subject),
            )
            await session.commit()
            return taken == 1

    async def renew(self) -> bool:
        """Renew the lease; False when it is not ours any more."""
        async with self._sessions() as session:
            done = await changed_rows(
                session,
                update(SyncLease)
                .where(SyncLease.name == self.name, SyncLease.holder == self.holder)
                .values(expires_at=self._clock() + TTL),
            )
            await session.commit()
            return done == 1

    async def release(self) -> None:
        """Free the lease; nothing when it is not ours any more."""
        async with self._sessions() as session:
            await session.execute(
                update(SyncLease)
                .where(SyncLease.name == self.name, SyncLease.holder == self.holder)
                .values(holder=None, expires_at=None, subject=None)
            )
            await session.commit()

    def held(self) -> AbstractAsyncContextManager[None]:
        """Renew the lease while the block runs, which raises `LostHoldError` once it is lost."""
        return renewed(self.renew, self._clock, self.name, self.holder)


async def is_held(session: AsyncSession, name: str) -> bool:
    """Whether a live holder has the lease `name`."""
    live = select(SyncLease.name).where(
        SyncLease.name == name, SyncLease.holder.is_not(None), SyncLease.expires_at >= now_utc()
    )
    return await session.scalar(live) is not None
