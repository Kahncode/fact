"""
Comparisons (`docs/spec/benchmarks.md`, Comparisons): setups compared with one of them, on benchmark tasks.

A *setup* is a variant of the comparison's experiment, or the default, on one runner pool (`fact.core.setups`). A
*comparison* (`Comparison`) runs each of its tasks (`ComparisonTask`) `runs_each` times in each of its setups; the
default's runs are the task's ordinary benchmark runs. Which runs count for it is never stored: they are found through
what they ran, the task, the variant, the version and the pool (`fact.api.comparison_runs`), so one run counts for every
comparison it serves.

It ends once, as `ComparisonEnding` says, and is never removed but with its project. Why it is going, waiting or done
otherwise is worked out from its runs.
"""

from datetime import datetime
from enum import StrEnum

from fact.core.db import Base
from fact.core.model_columns import _ts
from fact.core.setups import Setup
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
    experiment: Mapped[str] = mapped_column(String(100))  # "" for none: its setups are all the default
    # its setups, in the order its runs take turns: each one's variant (`default` for the default), and its pool's key
    variants: Mapped[list[str]] = mapped_column(JSON, default=list)
    pools: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")
    reference: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0"
    )  # which setup the others are read against
    runs_each: Mapped[int] = mapped_column(Integer)  # of each setup, on each task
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

    @property
    def setups(self) -> tuple[Setup, ...]:
        """Its setups, in order."""
        return tuple(Setup(variant=v, pool=p) for v, p in zip(self.variants, self.pools, strict=True))


class ComparisonTask(Base):
    """A benchmark task of a comparison; `left_out`, once set, says why it runs no more and counts in no result."""

    __tablename__ = "comparison_tasks"
    __table_args__ = (UniqueConstraint("comparison_id", "task_key", name="uq_comparison_tasks_comparison_task"),)

    id: Mapped[int] = mapped_column(primary_key=True)  # its tasks run and show in this order
    comparison_id: Mapped[int] = mapped_column(ForeignKey("comparisons.id"))
    task_key: Mapped[str] = mapped_column(String(300), index=True)
    left_out: Mapped[str | None] = mapped_column(Text)
