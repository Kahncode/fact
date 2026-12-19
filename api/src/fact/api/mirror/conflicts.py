"""
A write to the task mirror that met another writer of the same rows: roll back and write again, a bounded number of times.

The sync, the webhook, `POST /tasks/{key}/hydrate` and `start_next` write the same `tasks` rows, each in its own
order. Two of them inserting the same new row meet as an `IntegrityError`; two updating the same rows in opposite
orders meet as a Postgres deadlock (`fact.core.deadlocks`), which ends one of the two transactions. Either is a
*write conflict*: the transaction it ended is rolled back and written again, its rows read afresh, at most
`ATTEMPTS` times. Every other database error is raised as it is.
"""

from collections.abc import Awaitable, Callable

from fact.core.deadlocks import is_deadlock
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

ATTEMPTS = 3  # the first write and two more: one conflict is a race, three in a row leave it for later


def is_conflict(exc: BaseException) -> bool:
    """Whether `exc` is a write conflict: the same new row inserted meanwhile, or a deadlock."""
    return isinstance(exc, IntegrityError) or is_deadlock(exc)


async def committed[T](session: AsyncSession, write: Callable[[], Awaitable[T]], attempts: int = ATTEMPTS) -> T:
    """
    Run `write` and commit; on a write conflict roll back and run it again, at most `attempts` times in all.

    The last attempt's conflict is raised, and any other error at once. A rollback expires every row the session
    holds, so `write` reads again what it writes rather than reusing rows loaded before.
    """
    for attempt in range(1, attempts + 1):
        try:
            result = await write()
            await session.commit()
        except DBAPIError as exc:
            await session.rollback()
            if attempt == attempts or not is_conflict(exc):
                raise
        else:
            return result
    raise AssertionError  # unreachable: the last attempt returns or raises
