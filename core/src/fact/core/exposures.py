"""
Exposures (`docs/spec/21-experiments-and-benchmarks.md`, Experiments): that a run reached an experiment's branch.

Workflow code asks for an experiment with `self.experiment(name)` where it branches; the first call per experiment
records the run's exposure through the `record_exposure` control activity (`PUT /runs/{id}/exposures/{experiment}`):
the experiment, the arm the run is in (its variant, or `default`) and the stage it had reached. One row per run and
experiment, the first one kept. An experiment's analysis and its scorers count only exposed runs, so a run that never
reached the branch (a docs task, a planning run) never dilutes the result.
"""

from datetime import datetime

from fact.core.db import Base
from fact.core.model_columns import _ts
from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class RunExposure(Base):
    """A run's exposure to an experiment: its arm and the stage it had reached; one per run and experiment."""

    __tablename__ = "run_exposures"
    __table_args__ = (UniqueConstraint("run_id", "experiment", name="uq_run_exposures_run_experiment"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    experiment: Mapped[str] = mapped_column(String(100), index=True)
    variant: Mapped[str] = mapped_column(String(100))  # the arm: a variant's name, or `default`
    stage: Mapped[str | None] = mapped_column(String(100))  # the stage it had reached; None: before any
    recorded_at: Mapped[datetime] = _ts(nullable=False, default_now=True)
