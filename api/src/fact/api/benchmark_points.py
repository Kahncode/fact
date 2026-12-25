"""
A benchmark task's points (`fact.core.benchmarks.BenchmarkPoint`), read from its runs.

A point's runs are the benchmark runs started for it (`BenchmarkRun`) that count (`counts_as_run`: a start that never
reached Temporal does not; nor does a lost run, `LostRun`, which measured nothing) and ran its key: a run whose worker recorded another config or fact version (the version
changed while it waited) belongs to no point. A point is *full* once that many reach its `repetitions`, the runs still
going included, so a fill never starts more than it needs.

`point_out` aggregates the ended ones: how many, how many succeeded, the median and spread (lowest, highest) of cost,
machine time, wall time and each score (each run's latest value of that name), and the runtime versions its agent
steps saw (harness, its CLI version, the served model): recorded, never keyed.
"""

import statistics
from collections.abc import Sequence
from datetime import datetime

from fact.api.run_start import counts_as_run
from fact.core.benchmarks import BenchmarkPoint, BenchmarkRun
from fact.core.enums import RunOutcome, RunStatus
from fact.core.models import Run, Step
from fact.core.recovery_models import LostRun
from fact.core.score_models import RunScore
from pydantic import BaseModel, Field
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession


class PointSpread(BaseModel):
    """A measure over a point's ended runs: its median, lowest and highest, over `count` runs that have it."""

    median: float
    low: float
    high: float
    count: int


class PointRuntime(BaseModel):
    """What ran behind a harness name in a point's agent steps, as the harness reported it."""

    harness: str | None = None
    harness_version: str | None = None
    served_model: str | None = None


class PointOut(BaseModel):
    """One point of a benchmark task: its key, how full it is, and what its ended runs measured."""

    id: int
    task_key: str
    config_version: str
    fact_version: str
    experiment: str | None = None  # the forced variant's experiment; None: none forced
    variant: str | None = None
    repetitions: int
    full: bool
    created_at: datetime
    runs: int  # ended
    running: int  # started for it and not ended
    succeeded: int
    run_ids: list[str] = Field(default_factory=list)  # every run of it, oldest first
    cost_usd: PointSpread | None = None
    machine_seconds: PointSpread | None = None
    wall_seconds: PointSpread | None = None
    scores: dict[str, PointSpread] = Field(default_factory=dict)
    runtime_versions: list[PointRuntime] = Field(default_factory=list)


def ran_key(point: BenchmarkPoint, run: Run) -> bool:
    """Whether the run ran the point's key, or has not said yet (its worker records it when it starts)."""
    config_ok = run.config_version is None or run.config_version == point.config_version
    return config_ok and (run.fact_version is None or run.fact_version == point.fact_version)


async def point_runs(session: AsyncSession, points: Sequence[BenchmarkPoint]) -> dict[int, list[Run]]:
    """Return the runs of each point that count for it, oldest first."""
    by_id = {point.id: point for point in points}
    found: dict[int, list[Run]] = {point.id: [] for point in points}
    query = (
        select(BenchmarkRun.point_id, Run)
        .join(Run, Run.id == BenchmarkRun.run_id)
        .where(BenchmarkRun.point_id.in_(by_id), counts_as_run(), ~exists().where(LostRun.run_id == Run.id))
        .order_by(Run.created_at, Run.id)
    )
    for point_id, run in await session.execute(query):
        if ran_key(by_id[point_id], run):
            found[point_id].append(run)
    return found


def is_full(point: BenchmarkPoint, runs: Sequence[Run]) -> bool:
    return len(runs) >= point.repetitions


def _spread(values: Sequence[float]) -> PointSpread | None:
    if not values:
        return None
    return PointSpread(median=statistics.median(values), low=min(values), high=max(values), count=len(values))


async def _scores(session: AsyncSession, run_ids: Sequence[str]) -> dict[str, PointSpread]:
    """Each score's spread over the runs, each run's latest value of that name."""
    latest: dict[tuple[str, str], float] = {}
    query = select(RunScore).where(RunScore.run_id.in_(run_ids)).order_by(RunScore.recorded_at, RunScore.id)
    for score in await session.scalars(query):
        latest[score.run_id, score.name] = score.value
    by_name: dict[str, list[float]] = {}
    for (_, name), value in latest.items():
        by_name.setdefault(name, []).append(value)
    return {name: spread for name, values in sorted(by_name.items()) if (spread := _spread(values)) is not None}


async def _runtime_versions(session: AsyncSession, run_ids: Sequence[str]) -> list[PointRuntime]:
    query = (
        select(Step.harness, Step.harness_version, Step.served_model)
        .where(Step.run_id.in_(run_ids), Step.harness.is_not(None))
        .distinct()
    )
    seen = {(h, v, m) for h, v, m in await session.execute(query)}
    return [PointRuntime(harness=h, harness_version=v, served_model=m) for h, v, m in sorted(seen, key=str)]


async def point_out(session: AsyncSession, point: BenchmarkPoint, runs: Sequence[Run]) -> PointOut:
    """Aggregate the point's ended runs."""
    ended = [run for run in runs if run.status == RunStatus.FINISHED]
    ids = [run.id for run in ended]
    walls = [(run.ended_at - run.started_at).total_seconds() for run in ended if run.started_at and run.ended_at]
    return PointOut(
        id=point.id,
        task_key=point.task_key,
        config_version=point.config_version,
        fact_version=point.fact_version,
        experiment=point.experiment,
        variant=point.variant,
        repetitions=point.repetitions,
        full=is_full(point, runs),
        created_at=point.created_at,
        runs=len(ended),
        running=len(runs) - len(ended),
        succeeded=sum(run.outcome == RunOutcome.SUCCEEDED for run in ended),
        run_ids=[run.id for run in runs],
        cost_usd=_spread([float(run.cost_usd) for run in ended]),
        machine_seconds=_spread([run.machine_seconds for run in ended]),
        wall_seconds=_spread(walls),
        scores=await _scores(session, ids),
        runtime_versions=await _runtime_versions(session, ids),
    )


async def task_points(session: AsyncSession, project_id: int, task_key: str) -> list[PointOut]:
    """Return every point of the benchmark task, oldest first."""
    query = (
        select(BenchmarkPoint)
        .where(BenchmarkPoint.project_id == project_id, BenchmarkPoint.task_key == task_key)
        .order_by(BenchmarkPoint.created_at, BenchmarkPoint.id)
    )
    points = list(await session.scalars(query))
    runs = await point_runs(session, points)
    return [await point_out(session, point, runs[point.id]) for point in points]
