"""Database errors as SQLAlchemy raises them from asyncpg, for the tests of what meets another writer."""

from sqlalchemy.exc import OperationalError

DEADLOCK, CONNECTION_FAILURE = "40P01", "08006"  # SQLSTATEs: deadlock_detected, connection_failure


class _DriverError(Exception):
    """The DBAPI error under SQLAlchemy's: asyncpg's adapter carries the SQLSTATE as `sqlstate`."""

    def __init__(self, sqlstate: str) -> None:
        super().__init__(f"SQLSTATE {sqlstate}")
        self.sqlstate = sqlstate


def operational(sqlstate: str) -> OperationalError:
    """Return the `OperationalError` a statement fails with, carrying `sqlstate`."""
    return OperationalError("UPDATE tasks SET synced_at=$1 WHERE tasks.id = $2", {}, _DriverError(sqlstate))
