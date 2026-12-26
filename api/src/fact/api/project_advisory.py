"""
The Postgres lock that serializes `start_next` per project: a transaction-level advisory lock keyed by the project.

The holder keeps one session open, its transaction holding `pg_try_advisory_xact_lock(<project key>)`, from `acquire`
to `release`; committing (or the connection dropping, when its process dies) lets go, so the lock has no expiry to
renew. The transaction only holds the lock: every read and write `start_next` does goes through its own sessions.

`again` behaves as with the SQLite lease (`fact.api.project_lock`): a call that finds the project held records a
`pool_requests` row and returns at once. The holder, before letting go, deletes the row: one there means a call came
meanwhile, so it runs once more. After it commits it looks again, for a call whose request landed between that check
and the commit (it found the lock still held): it takes the lock again if it is free and runs for it, else whoever
took it meanwhile started after the request and serves it. So no call is lost.
"""

import contextlib
import hashlib

from fact.core.db import changed_rows
from fact.core.scheduler_models import ProjectRequest
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

_KEY_NAMESPACE = "fact.start_next.project:"


def advisory_key(name: str) -> int:
    """Return the advisory lock key of `name`, prefixed by what it locks: a signed 64-bit hash, the same in every process."""
    digest = hashlib.blake2b(name.encode(), digest_size=8).digest()
    return int.from_bytes(digest, "big", signed=True)


def project_key(project: str) -> int:
    """Return the project's advisory lock key."""
    return advisory_key(_KEY_NAMESPACE + project)


class AdvisoryLease:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], project: str) -> None:
        self._sessions, self.project, self._key = sessions, project, project_key(project)
        self._held: AsyncSession | None = None

    async def acquire(self) -> bool:
        """Take the project's lock; False when another call holds it (which then runs once more)."""
        if await self._try_lock():
            await self._take_request()  # this run starts now: it serves every call before it
            return True
        async with self._sessions() as session:
            await session.execute(insert(ProjectRequest).values(project=self.project).on_conflict_do_nothing())
            await session.commit()
        if await self._try_lock():  # the holder let go before the request landed: no one would run for this call
            await self._take_request()
            return True
        return False

    async def renew(self) -> bool:
        """Say whether the lock is still ours: a transaction-level lock lasts until its connection does."""
        if self._held is None:
            return False
        try:
            await self._held.execute(select(1))
        except Exception:  # noqa: BLE001  # the connection is gone, and the lock with it
            return False
        return True

    async def release(self) -> bool:
        """Let the lock go; False, keeping it, when a call came meanwhile: run once more, then release again."""
        if await self._take_request():
            return False
        await self._let_go()
        # False when a request landed just before the commit and the project was free: it is ours again, run once more
        return not await self._take_request(only_if_free=True)

    async def drop(self) -> None:
        """
        Let the lock go whatever was requested (the holder failed).

        It rolls back rather than commits, and never raises: the failure may be that very connection dropping, and an
        error here would hide it. Closing the session ends its transaction, and a dropped connection has let go already.
        """
        if self._held is not None:
            held, self._held = self._held, None
            with contextlib.suppress(Exception):
                await held.close()

    async def _try_lock(self) -> bool:
        session = self._sessions()
        try:
            taken = (await session.execute(select(func.pg_try_advisory_xact_lock(self._key)))).scalar_one()
        except BaseException:
            await session.close()
            raise
        if not taken:
            await session.close()
            return False
        self._held = session  # its transaction stays open: it holds the lock
        return True

    async def _take_request(self, *, only_if_free: bool = False) -> bool:
        """Delete the project's request; True when there was one (with `only_if_free`: and the lock is ours again)."""
        async with self._sessions() as session:
            found = await changed_rows(session, delete(ProjectRequest).where(ProjectRequest.project == self.project))
            if found != 1:
                return False
            if only_if_free and not await self._try_lock():
                return False  # the request stays for whoever holds the lock now (rolled back below)
            await session.commit()
            return True

    async def _let_go(self) -> None:
        if self._held is not None:
            held, self._held = self._held, None
            await held.commit()
            await held.close()
