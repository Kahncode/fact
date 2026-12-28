"""
ORM model of the runs the foreman found lost: open in the database, their workflow gone from Temporal.

`fact.api.foreman.lost_runs` writes it (`docs/spec/operations.md`, Backup and recovery). A lost run is restarted once: the
row names the run started in its place, so a restart that is lost in turn is not restarted again.
"""

from datetime import datetime

from fact.core.db import Base
from fact.core.model_columns import UTCDateTime
from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column


class LostRun(Base):
    __tablename__ = "lost_runs"

    run_id: Mapped[str] = mapped_column(String(32), ForeignKey("runs.id"), primary_key=True)
    lost_at: Mapped[datetime] = mapped_column(UTCDateTime())  # the pass that recorded it `stopped`
    # the run its task started again as; None: not restarted (`note` says why)
    restart_run_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("runs.id"), nullable=True, index=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)  # why its task was not started again, if it was not
