"""ORM models of the runners' heartbeats (`fact.api.capacity`) and the pools' pauses (`fact.api.pool_pauses`)."""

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
    hold: Mapped[str | None] = mapped_column(Text, nullable=True)  # why it advertises no free slot (Docker down)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PoolPause(Base):
    """
    A runner pool paused until a time (`PUT /api/v1/pools/{pool}/pause`): one row per pool, `fact.core.pool_pause`.

    A runner only moves `paused_until` later; a person clears it (`DELETE`). A row whose `paused_until` has passed
    holds nothing and stays until the next pause replaces it.
    """

    __tablename__ = "pool_pauses"

    pool: Mapped[str] = mapped_column(String(200), primary_key=True)
    paused_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str] = mapped_column(Text)
    set_by: Mapped[str] = mapped_column(String(300))  # `runner <machine id>`, or `person <who>`
    set_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
