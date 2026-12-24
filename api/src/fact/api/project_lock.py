"""
The database lock that serializes `start_next` per project: a lease row in `pool_locks`, safe across processes.

The API and the task sync pass are separate processes sharing one database, so an `asyncio.Lock` would not do.
`acquire` inserts the project's row (the primary key makes a second insert fail) or takes over one whose holder died
(`expires_at` passed). A call that finds the project held sets `again` and returns at once: the holder sees it in
`release`, which deletes the row only while `again` is unset, and runs once more for the caller it turned away, so no
event is lost; one whose `again` lands on no row (the holder let go in between) tries again from the insert. The holder
`renew`s the lease before each slot grant, re-read and start, so a long `start_next` keeps it. Each statement commits on its own:
no transaction stays open while `start_next` waits on GitHub or Temporal (SQLite has one writer at a time).

That is the SQLite lease. On Postgres `project_lease` hands out an `AdvisoryLease` instead (`fact.api.project_advisory`,
`docs/spec/hosting.md`): a transaction-level advisory lock keyed by the project, with the same `again`.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Protocol

from fact.api.project_advisory import AdvisoryLease
from fact.core.scheduler_models import ProjectLock
from sqlalchemy import delete, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

LEASE = timedelta(minutes=5)  # longer than one step of `start_next` (a grant, a re-read, a start), renewed before each


class Lease(Protocol):
    """What `start_next` holds for its project: `ProjectLease` on SQLite, `AdvisoryLease` on Postgres."""

    async def acquire(self) -> bool: ...
    async def renew(self) -> bool: ...
    async def release(self) -> bool: ...
    async def drop(self) -> None: ...


def project_lease(sessions: async_sessionmaker[AsyncSession], project: str) -> Lease:
    """Return the lease that serializes `start_next` for `project` on the database `sessions` reach."""
    if sessions.kw["bind"].dialect.name == "postgresql":
        return AdvisoryLease(sessions, project)
    return ProjectLease(sessions, project)


class ProjectLease:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], project: str) -> None:
        self._sessions, self.project, self.holder = sessions, project, uuid.uuid4().hex

    async def acquire(self) -> bool:
        """Take the project's lease; False when another call holds it (which then runs once more)."""
        while True:
            now = datetime.now(UTC)
            async with self._sessions() as session:
                session.add(ProjectLock(project=self.project, holder=self.holder, expires_at=now + LEASE, again=False))
                try:
                    await session.commit()
                except IntegrityError:
                    await session.rollback()
                else:
                    return True
                taken = await session.execute(
                    update(ProjectLock)
                    .where(ProjectLock.project == self.project, ProjectLock.expires_at < now)
                    .values(holder=self.holder, expires_at=now + LEASE, again=False)
                )
                if taken.rowcount == 1:  # type: ignore[attr-defined]
                    await session.commit()
                    return True
                asked = await session.execute(
                    update(ProjectLock).where(ProjectLock.project == self.project).values(again=True)
                )
                await session.commit()
                if asked.rowcount == 1:  # type: ignore[attr-defined]
                    return False
                # the holder let go between the insert and the update: no one would run for this call

    async def renew(self) -> bool:
        """Push the lease's expiry out again; False when it is not ours any more (it expired and was taken)."""
        async with self._sessions() as session:
            renewed = await session.execute(
                update(ProjectLock)
                .where(ProjectLock.project == self.project, ProjectLock.holder == self.holder)
                .values(expires_at=datetime.now(UTC) + LEASE)
            )
            await session.commit()
            return renewed.rowcount == 1  # type: ignore[attr-defined]

    async def release(self) -> bool:
        """Let the lease go; False, keeping it, when a call came meanwhile: run once more, then release again."""
        async with self._sessions() as session:
            gone = await session.execute(
                delete(ProjectLock).where(
                    ProjectLock.project == self.project, ProjectLock.holder == self.holder, ~ProjectLock.again
                )
            )
            if gone.rowcount == 1:  # type: ignore[attr-defined]
                await session.commit()
                return True
            renewed = await session.execute(
                update(ProjectLock)
                .where(ProjectLock.project == self.project, ProjectLock.holder == self.holder)
                .values(again=False, expires_at=datetime.now(UTC) + LEASE)
            )
            await session.commit()
            return renewed.rowcount != 1  # type: ignore[attr-defined]  # not ours any more: nothing to do

    async def drop(self) -> None:
        """Let the lease go whatever `again` says (the holder failed)."""
        async with self._sessions() as session:
            await session.execute(
                delete(ProjectLock).where(ProjectLock.project == self.project, ProjectLock.holder == self.holder)
            )
            await session.commit()
