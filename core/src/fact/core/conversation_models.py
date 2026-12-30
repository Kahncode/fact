"""ORM models of the task's conversation (`fact.core.conversation`), apart for their size."""

from datetime import datetime
from typing import Any

from fact.core.db import Base
from fact.core.model_columns import UTCDateTime
from sqlalchemy import JSON, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class TaskMessage(Base):
    """
    One message of a task's conversation, said in a run: one row per run and key, so a retried record adds none.

    The task is its run's (`project_id`, `task_key`), kept on the row so a task's conversation reads across its runs.
    """

    __tablename__ = "task_messages"
    __table_args__ = (
        UniqueConstraint("run_id", "key", name="uq_task_messages_run_key"),
        # the search of Chats' History (`fact.api.chat_history_search`) finds a word inside a message by it; SQLite has none
        Index(
            "ix_task_messages_body_trgm", "body", postgresql_using="gin", postgresql_ops={"body": "gin_trgm_ops"}
        ).ddl_if(dialect="postgresql"),
    )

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
    # what the agent asks with its reply (`fact.core.chat_questions.ChatQuestion`), and a person's answers to it
    # (`QuestionAnswer`), which `body` says too
    questions: Mapped[list[Any]] = mapped_column(JSON, default=list, server_default="[]")
    answers: Mapped[list[Any]] = mapped_column(JSON, default=list, server_default="[]")
    # what it shows, or its person attached (`fact.core.chat_files.ChatFile`): the bytes are in the artifact store, under its run
    files: Mapped[list[Any]] = mapped_column(JSON, default=list, server_default="[]")
    at: Mapped[datetime] = mapped_column(UTCDateTime())  # when it was said


class ChatUpload(Base):
    """
    A file a person uploaded for a chat's message (`fact.core.attached_files`), its bytes under `chat-uploads/<id>/`.

    Sent (`sent_at`), it is a file of the message (`TaskMessage.files`), its bytes the run's. A row lives a day.
    """

    __tablename__ = "chat_uploads"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))  # who uploaded it; None: nobody's row
    name: Mapped[str] = mapped_column(String(200))
    media_type: Mapped[str] = mapped_column(String(200))
    size: Mapped[int] = mapped_column(Integer)  # in bytes
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime())  # None: it waits for its message


class PendingInstruction(Base):
    """
    Instructions a person gave for a task's next run, kept apart as a Done or Reschedule happens with no run.

    The next run's start takes every one still pending (`run_id` NULL), oldest first, and sets `run_id` to it; a start
    that fails takes none. Once taken it also joins the conversation (`TaskMessage`) under that run.
    """

    __tablename__ = "pending_instructions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    task_key: Mapped[str] = mapped_column(String(200), index=True)
    author: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    at: Mapped[datetime] = mapped_column(UTCDateTime())  # when it was given
    run_id: Mapped[str | None] = mapped_column(ForeignKey("runs.id"), index=True)  # the run that took it


class ChatRead(Base):
    """
    When a person last opened a chat (`docs/spec/ui-chats.md`, Chats): its task, read by them alone.

    A chat is unread while its last message is newer than this (`fact.api.chats`); opening it sets `read_at` to now.
    """

    __tablename__ = "chat_reads"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    task_key: Mapped[str] = mapped_column(String(200), primary_key=True)
    read_at: Mapped[datetime] = mapped_column(UTCDateTime())
