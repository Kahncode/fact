"""
ORM model of each harness account's usage read (`fact.api.usage_reads`), apart from `fact.core.models`.

One row per account (`claude-<account uuid>`, `fact.core.claude_account`): who may read the account's usage endpoint
next and when. The windows themselves are `usage_windows` rows of the same account.
"""

from datetime import datetime

from fact.core.db import Base
from sqlalchemy import DateTime, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column


class UsageAccount(Base):
    """
    An account's shared usage read: granted to one runner per interval for the whole factory.

    A claim sets `read_claimed_until` (the winner's time to read and write the result) and `next_read_at` (the next
    interval); a refused read moves `next_read_at` further (`Retry-After`, else backoff) and counts `failures`.
    """

    __tablename__ = "usage_accounts"

    account: Mapped[str] = mapped_column(String(50), primary_key=True)
    read_claimed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    claimed_by: Mapped[str | None] = mapped_column(String(200), nullable=True)  # the machine the last claim went to
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # last successful read
    failures: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))  # refused reads in a row
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)  # why the last read failed
