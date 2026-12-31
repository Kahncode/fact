"""ORM models of what a chat's agent does in fact (`fact.api.auth.chat_gate`): its requests, and what its person allowed."""

from datetime import datetime
from typing import Any

from fact.core.db import Base
from fact.core.model_columns import UTCDateTime, new_id
from sqlalchemy import JSON, Boolean, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column


class ChatRequest(Base):
    """
    One call a chat's agent made that writes, or its first use of another project, and what became of it.

    It holds the exact call (`call`, matched by `call_hash`), the person it acts as and fact's words for it. One its
    person must answer starts `open`; one let through by what they allowed before starts `acting`. An answered one is
    `allowed` until the agent repeats the call, which makes it `acting`, then `done` or `failed`, or it is `denied`.

    `chat_run_id` is the chat: its first run, as it may take several (`fact.api.auth.chat_scope`).
    """

    __tablename__ = "chat_requests"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)  # the chat's
    chat_run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)  # the run whose agent asked
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    about_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)  # the project it acts on
    level: Mapped[str] = mapped_column(String(20))  # `fact.core.enums.ChatRequestLevel`
    state: Mapped[str] = mapped_column(String(20))  # `fact.core.enums.ChatRequestState`
    allowed_by: Mapped[str | None] = mapped_column(String(20))  # `fact.core.enums.ChatAllowance`; None: not allowed
    route: Mapped[str] = mapped_column(String(300))  # `<method> <path template>`: what "that action" means
    call_hash: Mapped[str] = mapped_column(String(64), index=True)  # SHA-256 of the exact call
    # `method`, `path`, `query` and `body`: up to 1 MB, so no list reads it
    call: Mapped[dict[str, Any]] = mapped_column(JSON, deferred=True, deferred_raiseload=True)
    words: Mapped[dict[str, Any]] = mapped_column(JSON)  # `fact.api.auth.chat_acts.Words`
    starts_run: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime())
    answered_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    told_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)  # its agent knows the answer
    ended_at: Mapped[datetime | None] = mapped_column(
        UTCDateTime(), nullable=True
    )  # the call was let through and ended


class ChatGrant(Base):
    """
    What a person allowed for one chat, beyond a single call: an action easy to undo, another project, or everything.

    Exactly one of `route` and `granted_project_id` is set; neither is Allow all actions, whose row goes when it is
    turned off (the audit log keeps both).
    """

    __tablename__ = "chat_grants"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)  # the chat's
    chat_run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    route: Mapped[str | None] = mapped_column(String(300))
    granted_project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), index=True)
    granted_at: Mapped[datetime] = mapped_column(UTCDateTime())
