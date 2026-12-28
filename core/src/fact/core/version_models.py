"""
ORM models of the factory versions the API has run, what each project version needs and the runs an upgrade restarts.

`fact.api.factory_versions` writes the first, `fact.api.version_needs` the second, `fact.api.upgrade_restarts` the third, `fact.api.breaking_upgrade` the
breaking upgrades a hosted deploy prepares (`BreakingUpgrade`).

The API records its own version at each start: a new factory SHA becomes current and the one before stops being
current then. When a version stopped being current is kept here, with the version, not on a worker's disk: the drain
limit counts from it (`docs/spec/upgrades.md`, Upgrades), and a runner started on an empty disk changes nothing of it.
"""

from datetime import datetime
from typing import Any

from fact.core.db import Base
from fact.core.model_columns import UTCDateTime
from sqlalchemy import JSON, Boolean, ForeignKey, String, Text, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column


class FactoryVersion(Base):
    __tablename__ = "factory_versions"

    factory_sha: Mapped[str] = mapped_column(String(40), primary_key=True)
    fact_version: Mapped[str] = mapped_column(String(32))
    current_at: Mapped[datetime] = mapped_column(UTCDateTime())  # when the API first ran it
    superseded_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)  # None: current


class VersionNeeds(Base):
    """
    The harnesses the workflows of one version of a project need, as a runner that loaded it said (`fact.core.harness_needs`).

    One row per build id, kept: a run stays on its own version. A project's newest version is the one reported last.
    """

    __tablename__ = "version_needs"
    __table_args__ = (UniqueConstraint("project_id", "version", name="uq_version_needs_project_version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    version: Mapped[str] = mapped_column(String(200))  # the build id, as `runs.worker_version`
    # of fact's built-in workflows served for the project, not of its own
    built_in: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    needs: Mapped[list[Any]] = mapped_column(JSON)  # a `WorkflowNeeds` for each workflow and scorer
    reported_at: Mapped[datetime] = mapped_column(UTCDateTime())  # when a runner last loaded it


class UpgradeRestart(Base):
    """
    A run an upgrade stopped to start its task again on the current version (`fact.api.upgrade_restarts`).

    One row per run, so however many runners of its project ask, it is stopped once (its insert decides who stops it)
    and its task started once (`claimed_at` decides who starts it). The stop limit counts from `stop_at`.
    """

    __tablename__ = "upgrade_restarts"

    run_id: Mapped[str] = mapped_column(String(32), ForeignKey("runs.id"), primary_key=True)
    # `drain_limit`, `breaking` (a breaking upgrade's): why it was stopped
    cause: Mapped[str] = mapped_column(String(20))
    stop_at: Mapped[datetime] = mapped_column(UTCDateTime())  # when it was asked to stop
    forced_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)  # terminated then
    # a call is starting its task again since then; an old one died part way, and another call takes it over
    claimed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    done_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)  # its task started again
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
    prepared_at: Mapped[datetime] = mapped_column(UTCDateTime())
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(20), nullable=True)  # `carried_out`, `withdrawn` or `expired`
