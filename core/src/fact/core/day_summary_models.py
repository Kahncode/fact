"""
Day summaries (`docs/spec/ui-insights.md`, Computed once, up to yesterday): a project's numbers of one UTC day, stored.

A `DaySummary` counts the runs created that day of one workflow and version; a `ProjectDay` holds the day's human
actions, and its row alone says the day was computed, as a day without a run has no `DaySummary`. Insights reads both in
place of the runs (`fact.api.day_summaries` writes and reads them). They are copies: deleted, they are computed again.
"""

from datetime import date, datetime
from typing import Any

from fact.core.db import Base
from fact.core.model_columns import _ts
from sqlalchemy import JSON, Boolean, Date, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class Computed:
    """Columns of both: how far a row can be trusted."""

    # its day is over, all its runs ended and none has a change set still open: never computed again
    settled: Mapped[bool] = mapped_column(Boolean)
    computed_at: Mapped[datetime] = _ts(nullable=False)
    definitions: Mapped[int] = mapped_column(Integer)  # the version of the numbers' definitions it was computed with


class DaySummary(Computed, Base):
    """The runs created on one day, of one workflow and version: counts, sums and each finished run's times and cost."""

    __tablename__ = "day_summaries"
    __table_args__ = (
        UniqueConstraint("project_id", "day", "workflow_type", "manifest_shape", name="uq_day_summaries_day_version"),
        Index("ix_day_summaries_version", "project_id", "workflow_type", "manifest_shape", "computed_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    day: Mapped[date] = mapped_column(Date)
    workflow_type: Mapped[str] = mapped_column(String(200))
    manifest_shape: Mapped[str] = mapped_column(
        String(64)
    )  # its runs' version; "" for runs with none (unique, so no NULL)
    sums: Mapped[dict[str, Any]] = mapped_column(JSON)  # `fact.api.day_figures.DaySums`
    # one entry per finished run, which medians and percentiles need (`fact.api.day_figures.RunValues`). Grows with the
    # runs, so a query that uses it names it and any other read raises
    run_values: Mapped[dict[str, Any]] = mapped_column(JSON, deferred=True, deferred_raiseload=True)
    # every move between stages a run of the version had made, on any day, when this was computed
    # (`fact.api.stage_moves`): `[source, target]` pairs
    moves: Mapped[list[list[str]]] = mapped_column(JSON, deferred=True, deferred_raiseload=True)


class ProjectDay(Computed, Base):
    """A day of a project that was computed, with its human actions (`fact.api.insight_actions`)."""

    __tablename__ = "project_days"
    __table_args__ = (UniqueConstraint("project_id", "day", name="uq_project_days_project_day"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    day: Mapped[date] = mapped_column(Date)
    actions_opened: Mapped[int] = mapped_column(Integer)
    actions_resolved: Mapped[int] = mapped_column(Integer)
    actions_outstanding: Mapped[int] = mapped_column(Integer)  # still open at the day's end
