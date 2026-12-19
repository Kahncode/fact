"""
ORM models of the factory versions the API has run and of the runs a cloud upgrade restarts, apart from `models`.

`fact.api.factory_versions` writes the first, `fact.api.upgrade_restarts` the second, `fact.api.breaking_upgrade` the
breaking upgrades a hosted deploy prepares (`BreakingUpgrade`).

The API records its own version at each start: a new factory SHA becomes current and the one before stops being
current then. When a version stopped being current is kept here, with the version, not on a worker's disk: the drain
limit counts from it (`docs/spec/upgrades.md`, Upgrades), and a control worker restarted on an empty disk finds it
again.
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
    # `long_wait` or `drain_limit` (the cloud upgrade's), `breaking` (a breaking upgrade's): why it was stopped
    cause: Mapped[str] = mapped_column(String(20))
    stop_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # when it was asked to stop
    forced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # terminated then
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # its task started again
    note: Mapped[str | None] = mapped_column(Text, nullable=True)  # why its task was not started again, if it was not


class BreakingUpgrade(Base):
    """
    A breaking upgrade a hosted deploy prepared (`fact.api.breaking_upgrade`): while one is open, nothing new starts.

    Open while `ended_at` is None and for an hour after `prepared_at` at most: a deploy that died never leaves the
    factory held. Its runs are the `upgrade_restarts` rows of cause `breaking`. Each row is kept once ended: history.
    """

    __tablename__ = "breaking_upgrades"

    id: Mapped[int] = mapped_column(primary_key=True)
    factory_sha: Mapped[str] = mapped_column(String(40))  # the commit the deploy puts in place
    from_sha: Mapped[str] = mapped_column(String(40))  # the commit the API ran when it was prepared
    reasons: Mapped[str] = mapped_column(Text)  # why it is breaking, one line each (`breaking_between`)
    prepared_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(20), nullable=True)  # `carried_out`, `withdrawn` or `expired`
