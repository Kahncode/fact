"""Every timestamp column of a model reads back as aware UTC, on SQLite too."""

import fact.core.models  # noqa: F401 - imports every model, which registers its table
from fact.core.db import Base
from sqlalchemy import DateTime


def test_no_model_column_is_a_plain_datetime() -> None:
    plain = [f"{c.table.name}.{c.name}" for t in Base.metadata.tables.values() for c in t.columns
             if isinstance(c.type, DateTime)]  # fmt: skip

    assert not plain, f"use `_ts` or `UTCDateTime`, not `DateTime`: {plain}"
