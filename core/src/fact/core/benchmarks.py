"""
Benchmarks (`docs/spec/benchmarks.md`, Benchmarks): fixed tasks replayed dry over time.

A *benchmark task* is an internal task that is a copy, `fact:<project>/bench-<n>` (`BenchmarkTask`): its mirror row
holds the title, body, work type, complexity and labels copied, this row the base SHA of each repository and
`copied_from`, the original's key, which fact never follows. Never ready for the scheduler, never closed but by its
deletion, never in the Tasks list.

A *benchmark run* is a dry run of one (trigger `benchmark`), fresh every time, started as a background run. Its results
are *points* (`BenchmarkPoint`): keyed by the task, the config version and the fact version its runs ran, each filled to
the project's `repetitions` (`BenchmarksConfig`). A *fill* (`BenchmarkFill`) runs the missing repetitions of its points;
a project has at most one open, and a trigger during it joins it. `BenchmarkState` is the project's current key, as its
runner last made a version current, and when its `drift` cron last ran a fill.

A comparison (`fact.core.comparisons`) starts benchmark runs too, some with a variant forced (`Forced`): their points
name it, and are on no timeline and in no fill.
"""

import re
from datetime import datetime

from fact.core.comparisons import Comparison
from fact.core.cron import cron_error
from fact.core.db import Base
from fact.core.model_columns import _ts
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import JSON, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

BENCH_TASK_PREFIX = "bench-"  # a benchmark task's name: `bench-<n>`, its key `fact:<project>/bench-<n>`
TASK_KEY = re.compile(r"^fact:[^/]+/bench-[0-9]+$")
DEFAULT_REPETITIONS = 3
MAX_REPETITIONS = 20
DELETED = "deleted"  # a deleted benchmark task's close reason


def is_benchmark_task(key: str) -> bool:
    """Whether `key` names a benchmark task: never ready for the scheduler, never in the Tasks list."""
    return TASK_KEY.fullmatch(key) is not None


def bench_task_name(n: int) -> str:
    """Return the name of the project's `n`th benchmark task (`fact:<project>/bench-<n>`)."""
    return f"{BENCH_TASK_PREFIX}{n}"


class BenchmarksConfig(BaseModel):
    """`benchmarks:` in `.fact/project.yaml`: how its benchmark tasks are replayed."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    repetitions: int = Field(default=DEFAULT_REPETITIONS, ge=1, le=MAX_REPETITIONS)  # the runs one point holds
    scorers: list[str] = []  # the scorers that score every benchmark run, by name (`.fact/scorers/`)
    on_change: bool = True  # fill the new point when a config version or a fact version is made current
    drift: str | None = None  # a 5-field cron (UTC): run the current key again for what changed outside the code

    @field_validator("drift")
    @classmethod
    def _valid_cron(cls, value: str | None) -> str | None:
        if value is not None and (error := cron_error(value)):
            raise ValueError(error)
        return value


class Forced(BaseModel):
    """A variant forced on a run (a comparison, Run on a task): `variant` of `experiment`, or its default (`DEFAULT_VARIANT`)."""

    model_config = ConfigDict(frozen=True)

    experiment: str = Field(min_length=1, max_length=100)
    variant: str = Field(min_length=1, max_length=100)

    @classmethod
    def of(cls, experiment: str | None, variant: str | None) -> Forced | None:
        """Return the variant stored as these two columns (a run's, a point's); None when none was forced."""
        if experiment is None or variant is None:
            return None
        return cls(experiment=experiment, variant=variant)


class BenchmarkTask(Base):
    """What a benchmark task holds beside its mirror row: where each repository starts, and what it was copied from."""

    __tablename__ = "benchmark_tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    task_key: Mapped[str] = mapped_column(String(300), unique=True)
    base_sha: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)  # full name -> the commit its runs start at
    copied_from: Mapped[str | None] = mapped_column(String(300))  # the original's key; None: written by hand
    created_at: Mapped[datetime] = _ts(nullable=False, default_now=True)
    deleted_at: Mapped[datetime | None] = _ts()  # deleted: its row closed, its runs and points kept as history


class BenchmarkPoint(Base):
    """
    One point of a benchmark task: its runs at one config version and fact version.

    `repetitions` is the project's when the point was made: once that many of its runs ran (`fact.api.benchmark_points`)
    it is full and never run again. A drift fill makes a new point of the same key beside a full one.

    One with `experiment` and `variant` only holds the runs a comparison forced that variant on, at that version: it is
    no point of the timeline, is in no fill and is never full.
    """

    __tablename__ = "benchmark_points"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    task_key: Mapped[str] = mapped_column(String(300), index=True)
    config_version: Mapped[str] = mapped_column(String(64))
    fact_version: Mapped[str] = mapped_column(String(32))
    experiment: Mapped[str | None] = mapped_column(String(100))  # a comparison's forced variant; None: the timeline's
    variant: Mapped[str | None] = mapped_column(String(100))
    repetitions: Mapped[int] = mapped_column(Integer, default=DEFAULT_REPETITIONS)
    created_at: Mapped[datetime] = _ts(nullable=False, default_now=True)


class BenchmarkRun(Base):
    """A benchmark run: the point it was started for and the scorers that score it once it ended."""

    __tablename__ = "benchmark_runs"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), primary_key=True)
    point_id: Mapped[int] = mapped_column(ForeignKey("benchmark_points.id"), index=True)
    scorers: Mapped[list[str]] = mapped_column(JSON, default=list)
    # the comparison that started it, whichever others it counts for; None: a fill did
    comparison_id: Mapped[int | None] = mapped_column(ForeignKey(Comparison.id))


class BenchmarkFill(Base):
    """
    A fill: the points whose missing repetitions it runs, and what asked for it; open until every one is full.

    A project has at most one open (`ended_at` None): a trigger during it adds its points to it.
    """

    __tablename__ = "benchmark_fills"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    points: Mapped[list[int]] = mapped_column(JSON, default=list)
    triggers: Mapped[list[str]] = mapped_column(JSON, default=list)  # `config`, `fact`, `drift`, `run`
    scorers: Mapped[list[str]] = mapped_column(JSON, default=list)  # the project's `benchmarks.scorers` when asked
    started_at: Mapped[datetime] = _ts(nullable=False, default_now=True)
    ended_at: Mapped[datetime | None] = _ts()


class BenchmarkState(Base):
    """The project's current key, as its runner last made a version current, and its last drift fill."""

    __tablename__ = "benchmark_states"

    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), primary_key=True)
    config_version: Mapped[str | None] = mapped_column(String(64))
    fact_version: Mapped[str | None] = mapped_column(String(32))
    current_at: Mapped[datetime | None] = _ts()  # when that key was made current
    drift_at: Mapped[datetime | None] = _ts()  # when the `drift` cron last started a fill
