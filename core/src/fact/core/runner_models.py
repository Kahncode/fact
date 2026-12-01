"""ORM model of the runners' heartbeats (`fact.api.capacity`), apart from `fact.core.models`."""

from datetime import datetime

from fact.core.db import Base
from sqlalchemy import DateTime, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column


class RunnerHeartbeat(Base):
    """
    What a runner last advertised on one pool (`PUT /api/v1/runner/heartbeat`): one row per pool and machine.

    `free` is what it advertised; `taken` counts the starts `start_next` gave it since (`fact.api.capacity.take`), so
    the pool's capacity is `free - taken` until its next heartbeat says again.
    """

    __tablename__ = "runner_heartbeats"

    pool: Mapped[str] = mapped_column(String(200), primary_key=True)
    machine_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    slots: Mapped[int] = mapped_column(Integer)
    free: Mapped[int] = mapped_column(Integer)
    taken: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    paused_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    hold: Mapped[str | None] = mapped_column(Text, nullable=True)  # why it advertises no free slot (Docker down)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
