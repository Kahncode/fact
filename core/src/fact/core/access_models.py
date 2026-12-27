"""
ORM models of access (`docs/spec/access.md`, Access comes from GitHub, one way): the people and their roles on projects.

`users` is one row per Supabase account (and the local sign-in's `local`), with its GitHub identity when it signed in
with GitHub; `project_access` is a person's role on a project, read from GitHub (`fact.api.project_access`). Every
access check reads these rows, never GitHub.
"""

from datetime import datetime

from fact.core.db import Base
from fact.core.enums import AccessSource
from fact.core.model_columns import UTCDateTime
from sqlalchemy import Boolean, ForeignKey, Integer, String, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column

LOCAL_USER = "local"  # the `supabase_id` of the local one-time sign-in's user, a factory admin


class User(Base):
    """A person who signed in; `factory_admin` comes from the Supabase account's `app_metadata` (the dashboard)."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    supabase_id: Mapped[str] = mapped_column(String(100), unique=True)  # the JWT's `sub`; `local` for local sign-in
    github_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    github_login: Mapped[str | None] = mapped_column(String(100), nullable=True)
    factory_admin: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime())


class ProjectAccess(Base):
    """A person's role on a project (`fact.core.enums.AccessRole`), from `source`, as last read at `checked_at`."""

    __tablename__ = "project_access"
    __table_args__ = (UniqueConstraint("user_id", "project_id", name="uq_project_access_user_project"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    role: Mapped[str] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(String(20), default=AccessSource.GITHUB)
    checked_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)
