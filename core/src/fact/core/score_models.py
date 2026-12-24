"""
ORM models: a run's scores (table `run_scores`) and the runs each scoring run was given (`scoring_run_targets`).

A score is a named number a scorer wrote about a run.

The scorers that write them are in `fact.core.scorers`; the runs they score in `fact.core.models`.
"""

from datetime import datetime

from fact.core.db import Base
from fact.core.model_columns import _ts
from sqlalchemy import Float, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class RunScore(Base):
    """
    A score: a named number about a run, written any time after it ended (`docs/spec/experiments.md`, Measures).

    One row per run, name, scorer and scorer version: writing the same again replaces its value. A changed scorer
    (its version, the config version of the `.fact/` it ran from) starts a new series beside the old one.
    """

    __tablename__ = "run_scores"
    __table_args__ = (
        UniqueConstraint("run_id", "name", "scorer", "scorer_version", name="uq_run_scores_run_name_scorer_version"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)  # the scored run
    name: Mapped[str] = mapped_column(String(100))  # whatever its scorer says: fact never knows the list
    value: Mapped[float] = mapped_column(Float)
    scorer: Mapped[str | None] = mapped_column(String(100))
    scorer_version: Mapped[str | None] = mapped_column(String(64))
    scoring_run_id: Mapped[str | None] = mapped_column(String(32))  # the run that wrote it
    note: Mapped[str | None] = mapped_column(Text)  # a judge's reason
    recorded_at: Mapped[datetime] = _ts(nullable=False, default_now=True)


class ScoringRunTarget(Base):
    """
    A run a scoring run was given to score: `runs.scores_runs`, a row each.

    So SQL counts how often a scorer was given a run (`fact.api.scorer_waits`) without reading every batch it ever had.
    """

    __tablename__ = "scoring_run_targets"

    scoring_run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), primary_key=True, index=True)  # the scored run
