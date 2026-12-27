"""
A project's hold in the database: one sync pass over it at a time (`projects.sync_*`).

Two instances of the service share the database while a deploy replaces one, and an API process catches a quiet project
up, so an `asyncio.Lock` would not do. A pass takes its project in one `UPDATE ... WHERE` it is free or its holder's
`sync_expires_at` passed: Postgres re-checks the `WHERE` on the row a concurrent taker committed, and SQLite has one
writer at a time, so two never both take it. The holder renews it every `RENEW` while it works (`held`); one that stops
renewing is dead after `TTL`, and the project is due (`fact.api.sync.due`), for another pass to take over.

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
from fact.core.models import Project
from sqlalchemy import ColumnElement, or_, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

log = get_logger(__name__)

TTL = timedelta(seconds=90)  # a holder that did not renew for this long is dead
RENEW = timedelta(seconds=20)

type Clock = Callable[[], datetime]


def _now() -> datetime:
    return datetime.now(UTC)


def holder_id() -> str:
    """Name one pass as a holder: this process's host and pid, and a random part."""
    return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"


def is_free(now: datetime) -> ColumnElement[bool]:
    """Match the projects no live pass holds, in a statement on `projects`."""
    return or_(Project.sync_holder.is_(None), Project.sync_expires_at < now)


class LostHoldError(Exception):
    """The hold expired and another pass took the project, or the project is gone: the work under it stops."""


class Hold:
    """The project `name` as one pass holds it."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession], name: str, clock: Clock = _now) -> None:
        self._sessions, self.name, self._clock = sessions, name, clock
        self.holder = holder_id()

    async def take(self, *where: ColumnElement[bool], next_due: datetime | None = None) -> bool:
        """
        Take the project if it is free, or its holder dead, and `where` still holds; whether it is ours now.

        `next_due`: when its next pass is due, None to leave that as it is.
        """
        now = self._clock()
        values: dict[str, Any] = {"sync_started_at": now, "sync_expires_at": now + TTL}
        if next_due is not None:
            values["sync_due_at"] = next_due
        return await self._write(is_free(now), *where, sync_holder=self.holder, **values)

    async def renew(self) -> bool:
        """Renew the hold; False when it is not ours any more."""
        return await self._write(Project.sync_holder == self.holder, sync_expires_at=self._clock() + TTL)

    async def release(self, due_at: datetime | None = None) -> None:
        """Free the project, due again at `due_at` when given; nothing when it is not ours any more."""
        due = {} if due_at is None else {"sync_due_at": due_at}
        await self._write(Project.sync_holder == self.holder, sync_holder=None, sync_expires_at=None, **due)

    async def _write(self, *where: ColumnElement[bool], **values: Any) -> bool:  # noqa: ANN401 - columns of `Project`
        async with self._sessions() as session:
            statement = update(Project).where(Project.name == self.name, *where).values(values)
            done = await changed_rows(session, statement.execution_options(synchronize_session=False))
            await session.commit()
            return done == 1

    @asynccontextmanager
    async def held(self) -> AsyncGenerator[None]:
        """
        Renew the hold every `RENEW` while the block runs; a renewal that finds it lost cancels the block.

        A renewal that raises is tried again at the next tick: the hold counts as lost only once renewals failed until
        its `TTL` ran out, when another pass may take it. The block then raises `LostHoldError`. The caller releases
        the hold itself.
        """
        task = asyncio.current_task()
        lost = asyncio.Event()

        async def renew() -> None:
            expires = self._clock() + TTL
            while True:
                await asyncio.sleep(RENEW.total_seconds())
                try:
                    ours = await self.renew()
                except Exception:  # a dropped connection, a locked SQLite: try again at the next tick
                    log.warning("task_sync_hold_renewal_failed", project=self.name, holder=self.holder, exc_info=True)
                    ours = self._clock() < expires
                else:
                    expires = self._clock() + TTL
                if not ours:
                    log.error("task_sync_hold_lost", project=self.name, holder=self.holder)
                    lost.set()
                    if task is not None:
                        task.cancel()
                    return

        renewer = asyncio.create_task(renew())
        try:
            yield
        except asyncio.CancelledError:
            if lost.is_set():
                raise LostHoldError(self.name) from None
            raise
        finally:
            renewer.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await renewer
