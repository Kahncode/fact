"""`is_deadlock`: Postgres's deadlock code alone, never another database error."""

import pytest
from fact.core.deadlocks import is_deadlock
from sqlalchemy.exc import OperationalError


class _DriverError(Exception):
    def __init__(self, sqlstate: str | None) -> None:
        super().__init__("driver error")
        self.sqlstate = sqlstate


@pytest.mark.parametrize(
    ("exc", "deadlock"),
    [
        (OperationalError("UPDATE tasks", {}, _DriverError("40P01")), True),
        (OperationalError("UPDATE tasks", {}, _DriverError("40001")), False),  # a serialization failure
        (OperationalError("UPDATE tasks", {}, _DriverError("08006")), False),  # a lost connection
        (OperationalError("UPDATE tasks", {}, Exception("database is locked")), False),  # SQLite: no code
        (RuntimeError("40P01"), False),
    ],
)
def test_only_postgres_deadlock_code_is_a_deadlock(exc: Exception, deadlock: bool) -> None:  # noqa: FBT001
    assert is_deadlock(exc) is deadlock
