"""
Recognise a Postgres deadlock: the one database error a writer of shared rows rolls back and tries again on.

Postgres ends one of two transactions that each wait on a row lock the other holds, with SQLSTATE `40P01`
(`deadlock_detected`); SQLAlchemy raises it as an `OperationalError` whose DBAPI error carries the code (asyncpg's
adapter sets `sqlstate`). Only that code is a deadlock: a lost connection or any other `OperationalError` is not, and
is raised as it is. SQLite has no row locks and never raises it.
"""

from sqlalchemy.exc import OperationalError

DEADLOCK_DETECTED = "40P01"


def is_deadlock(exc: BaseException) -> bool:
    """Whether `exc` is Postgres's `deadlock_detected` (SQLSTATE `40P01`)."""
    return isinstance(exc, OperationalError) and getattr(exc.orig, "sqlstate", None) == DEADLOCK_DETECTED
