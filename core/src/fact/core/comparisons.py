"""
Comparisons (`docs/spec/benchmarks.md`, Comparisons): an experiment's variants beside the default, on benchmark tasks.

A *comparison* (`Comparison`) runs each of its tasks (`ComparisonTask`) `runs_each` times with each of its variants
forced, and as often with the default, whose runs are the task's ordinary benchmark runs. Which runs count for it is
never stored: they are found through what they ran, the task, the variant and the version (`fact.api.comparison_runs`),
so one run counts for every comparison it serves.

It ends once, as `ComparisonEnding` says, and is never removed but with its project. Why it is going, waiting or done
otherwise is worked out from its runs.
"""

from datetime import datetime
from enum import StrEnum

from fact.core.db import Base
from fact.core.model_columns import _ts
from sqlalchemy import JSON, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class ComparisonEnding(StrEnum):
    FINISHED = "finished"  # every run it asked for ended
    STOPPED = "stopped"  # a person stopped it
    ENDED_EARLY = "ended_early"  # it could not go on: `Comparison.end_reason` says why


class Comparison(Base):
    """One comparison: what a person asked for, the version current then, and how it ended (None: it goes on)."""

    __tablename__ = "comparisons"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    experiment: Mapped[str] = mapped_column(String(100))
    variants: Mapped[list[str]] = mapped_column(JSON, default=list)  # those beside the default, as its runs take turns
    runs_each: Mapped[int] = mapped_column(Integer)  # of each variant, and of the default, on each task
    scorers: Mapped[list[str]] = mapped_column(JSON, default=list)  # the project's `benchmarks.scorers` when asked
    # the version current when it started: an earlier run counts for it when it ran that one
    config_version: Mapped[str] = mapped_column(String(64))
    fact_version: Mapped[str] = mapped_column(String(32))
    started_by_user: Mapped[int | None] = mapped_column(ForeignKey("users.id"))  # None: not known, or the service
    started_at: Mapped[datetime] = _ts(nullable=False, default_now=True)
    ended_at: Mapped[datetime | None] = _ts()
    ending: Mapped[str | None] = mapped_column(String(20))  # `ComparisonEnding`, once it ended
    end_reason: Mapped[str | None] = mapped_column(Text)  # why it ended early
    stopped_by_user: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class ComparisonTask(Base):
    """A benchmark task of a comparison; `left_out`, once set, says why it runs no more and counts in no result."""

    __tablename__ = "comparison_tasks"
    __table_args__ = (UniqueConstraint("comparison_id", "task_key", name="uq_comparison_tasks_comparison_task"),)

    id: Mapped[int] = mapped_column(primary_key=True)  # its tasks run and show in this order
    comparison_id: Mapped[int] = mapped_column(ForeignKey("comparisons.id"))
    task_key: Mapped[str] = mapped_column(String(300), index=True)
    left_out: Mapped[str | None] = mapped_column(Text)
