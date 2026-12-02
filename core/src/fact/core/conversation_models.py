"""ORM model of the task's conversation (`fact.core.conversation`), apart for its size."""

from datetime import datetime

from fact.core.db import Base
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class TaskMessage(Base):
    """
    One message of a task's conversation, said in a run: one row per run and key, so a retried record adds none.

    The task is its run's (`project_id`, `task_key`), kept on the row so a task's conversation reads across its runs.
    """

    __tablename__ = "task_messages"
    __table_args__ = (UniqueConstraint("run_id", "key", name="uq_task_messages_run_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    task_key: Mapped[str] = mapped_column(String(200), index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    key: Mapped[str] = mapped_column(String(100))
    stage_id: Mapped[str | None] = mapped_column(String(100))
    author_type: Mapped[str] = mapped_column(String(20))  # `AuthorType`
    author: Mapped[str] = mapped_column(String(200))
    source: Mapped[str] = mapped_column(String(20))  # `MessageSource`
    body: Mapped[str] = mapped_column(Text)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # when it was said
