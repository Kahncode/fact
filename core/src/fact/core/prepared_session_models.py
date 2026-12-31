"""ORM model of the sessions prepared while a person types (`fact.core.prepared_sessions`)."""

from datetime import datetime

from fact.core.db import Base
from fact.core.model_columns import UTCDateTime
from sqlalchemy import Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class PreparedSession(Base):
    """
    A person's prepared session in a project: the run id the first message's run takes, while fresh.

    One row per person and project: a prepare of the same chat while it is fresh keeps it, any other replaces it; the
    first message of a matching chat takes it (`task_key`: the chat's task, None for a new chat; `workflow`: `chat`,
    `edit` or `gate_chat`, a gate's). A cache of what was asked: no run references it, and taking it deletes it.
    """

    __tablename__ = "prepared_sessions"
    __table_args__ = (UniqueConstraint("project", "user_id"),)

    run_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project: Mapped[str] = mapped_column(String(200))
    user_id: Mapped[int] = mapped_column(Integer)
    workflow: Mapped[str] = mapped_column(String(20))  # `chat`, `edit` or `gate_chat`
    task_key: Mapped[str | None] = mapped_column(String(300), nullable=True)
    pool: Mapped[str | None] = mapped_column(String(200), nullable=True)  # the key of the pool it is prepared on
    created_at: Mapped[datetime] = mapped_column(UTCDateTime())
