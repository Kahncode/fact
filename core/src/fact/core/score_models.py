"""
ORM model: a run's scores, the named numbers its scorers wrote about it (table `run_scores`).

The scorers that write them are in `fact.core.scorers`; the runs they score in `fact.core.models`.
"""

from datetime import datetime

from fact.core.db import Base
from fact.core.model_columns import _ts
from sqlalchemy import Float, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class RunScore(Base):
    """
    A score: a named number about a run, written any time after it ended (`21-experiments-and-benchmarks.md`, Measures).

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
