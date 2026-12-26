"""
ORM model: an experiment's analysis that waits for its scorers (table `analysis_requests`, `fact.api.analysis_requests`).

What Analyze, or the `analyze` cron, asked: the experiment's runs that had ended then, scored once by each scorer it
listed. Kept in the database, so the scoring and the analysis after it go on whatever restarts.
"""

from datetime import datetime

from fact.core.db import Base
from fact.core.model_columns import _ts
from sqlalchemy import JSON, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

_WAITING = text("run_id IS NULL")


class AnalysisRequest(Base):
    """
    An analysis asked for whose runs are scored first; `run_id` is the analysis run, once it started.

    An experiment has at most one that waits (`run_id` None). Which runs it covers is read from `experiment` and
    `requested_at` (`fact.api.scorer_waits.analysed_runs`), never stored run by run.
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
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    experiment: Mapped[str] = mapped_column(String(100))
    scorers: Mapped[list[str]] = mapped_column(JSON, default=list)  # the experiment's `scorers` when it was asked
    requested_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))  # None: its cron, or the service
    by_cron: Mapped[bool] = mapped_column(default=False)
    requested_at: Mapped[datetime] = _ts(nullable=False, default_now=True)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("runs.id"))
