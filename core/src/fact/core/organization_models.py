"""ORM model of the organizations, the projects' owners (`fact.api.organizations`)."""

from fact.core.db import Base
from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column


class Organization(Base):
    """
    The owner of projects: one row, `default`, owns every project; the API ensures it at start.

    No UI or API of its own yet (`docs/spec/access.md`, Organizations are rows, not a UI).
    """

    __tablename__ = "organizations"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
