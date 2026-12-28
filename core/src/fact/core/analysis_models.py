"""
ORM model: an analysis asked for (table `analysis_requests`, `fact.api.analysis_requests`), an experiment's or a comparison's.

What Analyze, or the `analyze` cron, asked: the experiment's runs that had ended then, scored once by each scorer it
listed. Or a comparison's report: asked as the comparison finishes, in the same transaction, or by a person for one that
ended otherwise. Kept in the database, so the scoring and the analysis after it go on whatever restarts.
"""

from datetime import datetime

from fact.core.db import Base
from fact.core.model_columns import _ts
from sqlalchemy import JSON, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

_WAITING = text("run_id IS NULL AND comparison_id IS NULL")
_COMPARISON_WAITING = text("run_id IS NULL AND comparison_id IS NOT NULL")


class AnalysisRequest(Base):
    """
    An analysis asked for whose runs are scored first; `run_id` is the analysis run, once it started.

    An experiment has at most one that waits (`run_id` None), and so has a comparison. Which runs it covers is read from `experiment` and
    `requested_at` (`fact.api.scorer_waits.analysed_runs`), or are those that count for the comparison: never stored run by run.
    """

    __tablename__ = "analysis_requests"
    __table_args__ = (
        Index(
            "uq_analysis_requests_waiting",
            "project_id",
            "experiment",
            unique=True,
            sqlite_where=_WAITING,
            postgresql_where=_WAITING,
        ),
        Index(
            "uq_analysis_requests_comparison_waiting",
            "comparison_id",
            unique=True,
            sqlite_where=_COMPARISON_WAITING,
            postgresql_where=_COMPARISON_WAITING,
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    experiment: Mapped[str] = mapped_column(String(100))  # "": its comparison is of runner pools alone
    # the comparison reported on, of `experiment`; None: the experiment itself is analysed
    comparison_id: Mapped[int | None] = mapped_column(ForeignKey("comparisons.id"))
    scorers: Mapped[list[str]] = mapped_column(JSON, default=list)  # the experiment's, or the comparison's, when asked
    requested_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))  # None: `by_cron`, or the service
    by_cron: Mapped[bool] = mapped_column(default=False)  # fact asked: the experiment's cron, or a finished comparison
    requested_at: Mapped[datetime] = _ts(nullable=False, default_now=True)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("runs.id"))
