"""ORM model of the audit log (`fact.api.audit`), apart for its size."""

from datetime import datetime
from typing import Any

from fact.core.db import Base
from fact.core.model_columns import _ts
from sqlalchemy import JSON, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column


class AuditEntry(Base):
    """
    One action a person took, appended by `fact.api.audit.record` and never updated: the audit log.

    `actor` is the person's `users.id`, never anonymized; `via` is `factory_admin` when a factory admin acted on a
    project they have no role on. `project_id` is the project acted on (None for a factory-wide action, and for a
    project's own deletion, whose name is in `subject`); a project's rows go with it (`fact.api.project_delete`).
    """

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = _ts(nullable=False, default_now=True)
    actor: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    via: Mapped[str | None] = mapped_column(String(20))  # `factory_admin` (`fact.core.enums.AuditVia`)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), index=True)
    action: Mapped[str] = mapped_column(String(50))  # `run.stop`, `gate.answer`, ... (`fact.api.audit`)
    subject: Mapped[str] = mapped_column(String(300))  # what it was done to: a run id, a task key, a project name
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, server_default="{}")


class PoolAuditEntry(Base):
    """
    What fact did to a runner pool by itself, with no person as its actor: the pool's own entries of the audit log.

    Appended by `fact.api.audit.record_pool` and never updated. A table of its own as `audit_log.actor` is a person's,
    NOT NULL, which only a breaking migration changes. A project's rows go with it (`fact.api.project_delete`).
    """

    __tablename__ = "pool_audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = _ts(nullable=False, default_now=True)
    pool: Mapped[str] = mapped_column(String(200), index=True)  # keyed `<project>/<pool>`
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)  # the run whose step raised it
    action: Mapped[str] = mapped_column(String(50))  # `pool.pause`
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, server_default="{}")  # machine, step, reason
