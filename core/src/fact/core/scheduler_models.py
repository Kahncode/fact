"""
ORM models of the scheduler (`fact.api.scheduler`): its switch, the halt, the projects' locks, the pools' grants, and the retired usage gate's answer.

Only Postgres-compatible column types, like `fact.core.models`.
"""

from datetime import datetime
from typing import Any

from fact.core.db import Base
from fact.core.model_columns import _ts
from sqlalchemy import JSON, Boolean, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column


class SchedulerSwitch(Base):
    """Dev only: whether `start_next` starts new work (`fact scheduler on|off`); one row (`id` 1), none means on."""

    __tablename__ = "scheduler_switch"

    id: Mapped[int] = mapped_column(primary_key=True)
    on: Mapped[bool] = mapped_column(Boolean)
    updated_at: Mapped[datetime] = _ts(nullable=False, default_now=True)


class FactoryHalt(Base):
    """
    The kill switch's halt (`fact.api.factory_halt`): while its one row (`id` 1) exists, nothing new starts anywhere.

    `start_next` starts no task and grants no slot, and every start is refused (409); releasing deletes the row.
    """

    __tablename__ = "factory_halt"

    id: Mapped[int] = mapped_column(primary_key=True)
    halted_at: Mapped[datetime] = _ts(nullable=False)
    set_by: Mapped[str] = mapped_column(String(300))  # a person's GitHub login, or `service token`
    reason: Mapped[str] = mapped_column(Text)


class UsageGateAnswer(Base):
    """
    Retired: the API's usage gate kept its last answer here (table `usage_gate`).

    Nothing reads or writes it since runners advertise their capacity (`fact.core.capacity`); the table stays until a
    breaking migration drops it.
    """

    __tablename__ = "usage_gate"

    id: Mapped[int] = mapped_column(primary_key=True)
    answer: Mapped[dict[str, Any]] = mapped_column(JSON)
    stalls: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = _ts(nullable=False, default_now=True)


class ProjectLock(Base):
    """
    The lease that serializes `start_next` for one project (`fact.api.project_lock`): a row while a call holds it.

    `again` asks the holder to run once more before it lets go: a call that found the project held set it. The column is
    named `pool` from when the lock was a pool's.
    """

    __tablename__ = "pool_locks"

    project: Mapped[str] = mapped_column("pool", String(200), primary_key=True)
    holder: Mapped[str] = mapped_column(String(32))
    expires_at: Mapped[datetime] = _ts(nullable=False)  # a holder that died lets go here
    again: Mapped[bool] = mapped_column(Boolean, default=False)


class ProjectRequest(Base):
    """On Postgres, `ProjectLock.again`: a call found the project's advisory lock held (`fact.api.project_advisory`)."""

    __tablename__ = "pool_requests"

    project: Mapped[str] = mapped_column("pool", String(200), primary_key=True)
    requested_at: Mapped[datetime] = _ts(nullable=False, default_now=True)


class PoolGrant(Base):
    """
    When a pool was last given a run: a start on it, or a slot asked back (`fact.api.pool_loads`); one row per pool.

    Of a project's pools of equal priority with as many runs each, the one given a run the longest ago is next.
    """

    __tablename__ = "pool_grants"

    pool: Mapped[str] = mapped_column(String(200), primary_key=True)
    granted_at: Mapped[datetime] = _ts(nullable=False)
