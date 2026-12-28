"""
A project's hold in the database: one sync pass over it at a time (`projects.sync_*`).

Two instances of the foreman share the database while a deploy replaces one, and an API process catches a quiet project
up, so an `asyncio.Lock` would not do. A pass takes its project in one `UPDATE ... WHERE` it is free or its holder's
`sync_expires_at` passed: Postgres re-checks the `WHERE` on the row a concurrent taker committed, and SQLite has one
writer at a time, so two never both take it. The holder renews it while it works (`held`,
`fact.api.sync.renewal`); one that stops renewing is dead after `TTL`, and the project is due (`fact.api.sync.due`), for
another pass to take over.

Each statement commits on its own, in a session of its own: no transaction stays open while a pass waits on GitHub.
"""

from contextlib import AbstractAsyncContextManager
from datetime import datetime
from typing import Any

from fact.api.sync.renewal import TTL, Clock, holder_id, now_utc, renewed
from fact.core.db import changed_rows
from fact.core.models import Project
from sqlalchemy import ColumnElement, or_, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


def is_free(now: datetime) -> ColumnElement[bool]:
    """Match the projects no live pass holds, in a statement on `projects`."""
    return or_(Project.sync_holder.is_(None), Project.sync_expires_at < now)


class Hold:
    """The project `name` as one pass holds it."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession], name: str, clock: Clock = now_utc) -> None:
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

    def held(self) -> AbstractAsyncContextManager[None]:
        """Renew the hold while the block runs, which raises `LostHoldError` once it is lost."""
        return renewed(self.renew, self._clock, self.name, self.holder)
