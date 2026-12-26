"""
The task sync service's leases in the database (`sync_leases`): one full pass, one first sync, one reader of a repository at a time.

Two instances of the service share the database while a deploy replaces one, so an `asyncio.Lock` would not do. A
holder takes the lease's row in one `UPDATE ... WHERE` it is free or its `expires_at` passed: Postgres re-checks the
`WHERE` on the row a concurrent taker committed, and SQLite has one writer at a time, so two never both take it. The
holder renews it every `RENEW` while it works (`held`); a holder that stops renewing is dead after `TTL`, and the next
taker takes it over. A release frees the row and keeps it, with when the last pass started and whether it ended.

Each statement commits on its own, in a session of its own: no transaction stays open while a pass waits on GitHub.
"""

import asyncio
import contextlib
import os
import socket
import uuid
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from fact.core.db import changed_rows
from fact.core.logging import get_logger
from fact.core.task_mirror_models import SyncLease
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

log = get_logger(__name__)

FULL_PASS = "full_pass"  # noqa: S105 - a lease name, no password
FIRST_SYNC = "first_sync"
TTL = timedelta(seconds=90)  # a holder that did not renew for this long is dead
RENEW = timedelta(seconds=20)

type Clock = Callable[[], datetime]


def _now() -> datetime:
    return datetime.now(UTC)


def holder_id() -> str:
    """Name this process as a holder: its host and pid, and a random part (a pid is reused)."""
    return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"


class LostLeaseError(Exception):
    """The lease expired and another holder took it: the work under it stops."""


class Lease:
    """One lease (`name`) as `holder` holds it."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession], name: str, holder: str, clock: Clock = _now) -> None:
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

    async def acquire(self, subject: str | None = None) -> bool:
        """Take the lease if it is free, ours or its holder is dead; whether it is ours now."""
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

    async def update(self, **values: Any) -> bool:  # noqa: ANN401 - columns of `SyncLease`
        """Renew the lease and write `values` with it; False when it is not ours any more."""
        async with self._sessions() as session:
            done = await changed_rows(
                session,
                update(SyncLease)
                .where(SyncLease.name == self.name, SyncLease.holder == self.holder)
                .values(expires_at=self._clock() + TTL, **values),
            )
            await session.commit()
            return done == 1

    async def release(self, **values: Any) -> None:  # noqa: ANN401 - columns of `SyncLease`
        """Free the lease, writing `values` with it; nothing when it is not ours any more."""
        async with self._sessions() as session:
            await session.execute(
                update(SyncLease)
                .where(SyncLease.name == self.name, SyncLease.holder == self.holder)
                .values(holder=None, expires_at=None, subject=None, **values)
            )
            await session.commit()

    async def row(self) -> SyncLease | None:
        async with self._sessions() as session:
            return await session.get(SyncLease, self.name)

    @asynccontextmanager
    async def held(self) -> AsyncGenerator[None]:
        """
        Renew the lease every `RENEW` while the block runs; a renewal that finds it lost cancels the block.

        A renewal that raises is tried again at the next tick: the lease counts as lost only once renewals failed until
        its `TTL` ran out, when another holder may take it. The block then raises `LostLeaseError`. The caller releases
        the lease itself.
        """
        task = asyncio.current_task()
        lost = asyncio.Event()

        async def renew() -> None:
            expires = self._clock() + TTL
            while True:
                await asyncio.sleep(RENEW.total_seconds())
                try:
                    ours = await self.update()
                except Exception:  # a dropped connection, a locked SQLite: try again at the next tick
                    log.warning("task_sync_lease_renewal_failed", lease=self.name, holder=self.holder, exc_info=True)
                    ours = self._clock() < expires
                else:
                    expires = self._clock() + TTL
                if not ours:
                    log.error("task_sync_lease_lost", lease=self.name, holder=self.holder)
                    lost.set()
                    if task is not None:
                        task.cancel()
                    return

        renewer = asyncio.create_task(renew())
        try:
            yield
        except asyncio.CancelledError:
            if lost.is_set():
                raise LostLeaseError(self.name) from None
            raise
        finally:
            renewer.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await renewer


async def live_subject(session: AsyncSession, name: str, now: datetime | None = None) -> str | None:
    """Return what the live holder of lease `name` reads now; None when it is free, dead or reads nothing of one."""
    row = await session.scalar(select(SyncLease).where(SyncLease.name == name))
    if row is None or row.holder is None or row.expires_at is None:
        return None
    return row.subject if row.expires_at >= (now or _now()) else None
