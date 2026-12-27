"""ORM model of each repository's default branch checks, as fact last read them (`fact.api.branch_checks`)."""

from datetime import datetime
from typing import Any

from fact.core.db import Base
from fact.core.model_columns import UTCDateTime
from sqlalchemy import JSON, Boolean, String
from sqlalchemy.orm import Mapped, mapped_column


class BranchChecks(Base):
    """
    A repository's default branch head and whether its checks failed: a cache of GitHub, so reading it never calls it.

    One row per repository, shared by every project registering it; none until it is first read. A head whose checks
    still run leaves the row as it was, so red stays red and green stays green until they finish.
    """

    __tablename__ = "branch_checks"

    full_name: Mapped[str] = mapped_column(String(300), primary_key=True)  # `owner/repo`, lower-cased
    branch: Mapped[str] = mapped_column(String(200))  # the default branch it was read on
    sha: Mapped[str] = mapped_column(String(64))  # the branch's head commit it was read at
    red: Mapped[bool] = mapped_column(Boolean)  # a check run or status on that commit concluded failed
    failed: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)  # each failed check: `name`, `url`
    read_at: Mapped[datetime] = mapped_column(UTCDateTime())
