"""
ORM models of the factory versions the API has run and of the runs a cloud upgrade restarts, apart from `models`.

`fact.api.factory_versions` writes the first, `fact.api.upgrade_restarts` the second.

The API records its own version at each start: a new factory SHA becomes current and the one before stops being
current then. When a version stopped being current is kept here, with the version, not on a worker's disk: the drain
limit counts from it (`docs/spec/19-cloud.md`, Upgrades), and a control worker restarted on an empty disk finds it again.
"""

from datetime import datetime

from fact.core.db import Base
from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column


class FactoryVersion(Base):
    __tablename__ = "factory_versions"

    factory_sha: Mapped[str] = mapped_column(String(40), primary_key=True)
    fact_version: Mapped[str] = mapped_column(String(32))
    current_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # when the API first ran it
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # None: current


class UpgradeRestart(Base):
    """
    A run the cloud upgrade stopped to start its task again on the current version (`fact.cli.cloud_upgrade`).

    Its progress is kept here, not on the control worker's disk, so a control worker restarted part way (a crash, a
    redeploy) finds the runs it asked to stop and starts their tasks again; the stop limit counts from `stop_at`.
    """

    __tablename__ = "upgrade_restarts"

    run_id: Mapped[str] = mapped_column(String(32), ForeignKey("runs.id"), primary_key=True)
    cause: Mapped[str] = mapped_column(String(20))  # `long_wait` or `drain_limit`: why it was stopped
    stop_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # when it was asked to stop
    forced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # terminated then
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # its task started again
    note: Mapped[str | None] = mapped_column(Text, nullable=True)  # why its task was not started again, if it was not
