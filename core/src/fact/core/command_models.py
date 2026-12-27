"""ORM model of the commands each repository's sessions last reported, per harness (`fact.api.routers.reported_commands`)."""

from datetime import datetime
from typing import Any

from fact.core.db import Base
from fact.core.model_columns import UTCDateTime
from sqlalchemy import JSON, String
from sqlalchemy.orm import Mapped, mapped_column


class ReportedCommands(Base):
    """
    The commands a person can start a chat's message with, as the last session of a repository on a harness listed them.

    One row per repository and harness, shared by every project registering it, replaced at each report; none until a
    session first reported (`docs/spec/ui-chats.md`, The composer: the menu shows the last list before a chat starts).
    """

    __tablename__ = "reported_commands"

    full_name: Mapped[str] = mapped_column(String(300), primary_key=True)  # `owner/repo`, lower-cased
    harness: Mapped[str] = mapped_column(String(100), primary_key=True)  # its name (`fact.core.harness_spec.Harness`)
    commands: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list
    )  # `fact.core.harness_commands.AgentCommand`
    reported_at: Mapped[datetime] = mapped_column(UTCDateTime())
