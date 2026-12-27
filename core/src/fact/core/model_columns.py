"""The column types and defaults the ORM models share: ids, moments stored as aware UTC, amounts in USD."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import DateTime, Numeric, TypeDecorator
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import Mapped, mapped_column

USD = Numeric(12, 6)


def new_id() -> str:
    return uuid.uuid4().hex


def utcnow() -> datetime:
    return datetime.now(UTC)


def as_utc(moment: datetime) -> datetime:
    """Return `moment` as aware UTC, a naive one taken as UTC: for outside input (a column already reads back so)."""
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


class UTCDateTime(TypeDecorator[datetime]):
    """
    A moment, stored and read back as timezone-aware UTC.

    SQLite drops the zone, so a value would come back naive; this reads every value back as aware UTC (a naive one
    is UTC: fact writes only UTC), so the API emits `...+00:00` and Python compares aware moments only.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:  # noqa: ARG002
        if value is None or value.tzinfo is None:
            return value
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:  # noqa: ARG002
        return None if value is None else as_utc(value)


def _ts(*, nullable: bool = True, default_now: bool = False) -> Mapped[Any]:
    return mapped_column(UTCDateTime(), nullable=nullable, default=utcnow if default_now else None)
