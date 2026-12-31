"""ORM models of the notifications sent to a person's devices (`docs/spec/notifications.md`, On a device; `fact.api.push`)."""

from datetime import datetime

from fact.core.db import Base
from fact.core.model_columns import _ts
from sqlalchemy import JSON, Boolean, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column


class PushDevice(Base):
    """
    A browser a person turned **Notify this device** on in: its push subscription, and what it was last sent.

    `known` holds the keys of what waits (`fact.api.push.waiting.Waiting.key`) this device needs no alert for any more,
    sent or deliberately not; `shown` those its notifications hold, one for the chats and one for everything else
    (`fact.api.push.decision.group_of`), none for a group that has no notification. `version` goes up with each change of
    either, so of two deliveries at once only one sends.
    """

    __tablename__ = "push_devices"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    endpoint: Mapped[str] = mapped_column(Text, unique=True)  # the push service's address for this browser
    p256dh: Mapped[str] = mapped_column(String(200))  # the browser's public key, base64url
    auth_secret: Mapped[str] = mapped_column(String(100))  # what its messages are encrypted with, base64url
    browser: Mapped[str | None] = mapped_column(
        String(64)
    )  # the browser's own id (`LastUse`), None before its next visit
    known: Mapped[list[str]] = mapped_column(JSON, default=list)
    shown: Mapped[list[str]] = mapped_column(JSON, default=list)
    version: Mapped[int] = mapped_column(Integer, default=0)
    failures: Mapped[int] = mapped_column(Integer, default=0)  # sends failed in a row: each waits longer for the next
    created_at: Mapped[datetime] = _ts(nullable=False, default_now=True)


class PushCheck(Base):
    """
    A moment to look again at what waits: on the people of a project, on one person, or on everyone with a device.

    Written in the transaction of what it is about (`fact.api.push_checks`), so it survives a restart; deleted once done.
    """

    __tablename__ = "push_checks"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    due_at: Mapped[datetime] = _ts(nullable=False)


class OpenView(Base):
    """What a person has in view in one tab, as the tab last said (`seen_at`): gone, or too old, once it is hidden."""

    __tablename__ = "open_views"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # the tab's, which it makes
    chat_run_id: Mapped[str | None] = mapped_column(String(64))  # the run of the chat it shows
    in_use: Mapped[bool] = mapped_column(Boolean)  # the person used the tab in the last moments
    browser: Mapped[str | None] = mapped_column(String(64))  # its browser's own id, None as an older API stored it
    used_at: Mapped[datetime | None] = _ts()  # when the person last used the tab, None unless `in_use`
    seen_at: Mapped[datetime] = _ts(nullable=False)


class LastUse(Base):
    """The browser a person last used fact in, notified or not: a device of theirs there is notified first."""

    __tablename__ = "last_uses"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    browser: Mapped[str] = mapped_column(String(64))  # the browser's own id, which it makes and keeps
    used_at: Mapped[datetime] = _ts(nullable=False)
