"""
A benchmark task's points (`fact.core.benchmarks.BenchmarkPoint`), read from its runs.

A point's runs are the benchmark runs started for it (`BenchmarkRun`) that count (`counts_as_run`: a start that never
reached Temporal does not; nor does a lost run, `LostRun`, which measured nothing) and ran its key: a run whose worker
recorded another config or fact version (the version changed while it waited) belongs to no point. A comparison's
point (a variant forced) counts its runs whatever version they ran, each saying which (`PointRun`). A point is *full*
once that many reach its `repetitions`, the runs still going included, so a fill never starts more than it needs.

`points_out` aggregates the ended ones: how many, how many succeeded, the median and spread (lowest, highest) of cost,
machine time, wall time and each score (each run's latest value of that name), and the runtime versions its agent
steps saw (harness, its CLI version, the served model): recorded, never keyed. It reads every point it is given in
three queries, however many: `task_points` gives it a task's newest, `recent_points` each task's newest of a list.
"""

import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from fact.api.run_start import counts_as_run
from fact.core.benchmarks import BenchmarkPoint, BenchmarkRun
from fact.core.enums import RunOutcome, RunStatus
from fact.core.models import Run, Step
from fact.core.recovery_models import LostRun
from fact.core.score_models import RunScore
from pydantic import BaseModel, Field
from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

RUN_COLUMNS = (  # what a point reads of its runs
    Run.status,
    Run.outcome,
    Run.config_version,
    Run.fact_version,
    Run.cost_usd,
    Run.machine_seconds,
    Run.created_at,
    Run.started_at,
    Run.ended_at,
)
MAX_POINTS = 200  # a task's points read at once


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


class PointRun(BaseModel):
    """One run of a point, going or ended."""

    id: str
    status: RunStatus
    outcome: RunOutcome | None = None
    cost_usd: float
    machine_seconds: float
    created_at: datetime
    config_version: str | None = None  # what it ran on: a comparison's runs may differ; None until its worker says
    fact_version: str | None = None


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
    run_list: list[PointRun] = Field(default_factory=list)  # every run of it, oldest first
    cost_usd: PointSpread | None = None
    machine_seconds: PointSpread | None = None
    wall_seconds: PointSpread | None = None
    scores: dict[str, PointSpread] = Field(default_factory=dict)
    # the score names, a scorer's main one (named as the scorer is) before the others, then by name
    score_names: list[str] = Field(default_factory=list)
    runtime_versions: list[PointRuntime] = Field(default_factory=list)


def ran_key(point: BenchmarkPoint, run: Run) -> bool:
    """Whether the run ran the point's key, or has not said yet; a comparison's run counts whatever it ran."""
    if point.forced is not None:
        return True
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
        .options(load_only(*RUN_COLUMNS))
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


@dataclass(frozen=True)
class _Scores:
    """A point's scores: each name's spread, and the names in the order they show."""

    spreads: dict[str, PointSpread] = field(default_factory=dict)
    names: list[str] = field(default_factory=list)


async def _scores(session: AsyncSession, runs: Mapping[int, Sequence[str]]) -> dict[int, _Scores]:
    """Each point's scores over its runs (ids by point), each run's latest value of that name."""
    point_of = {run_id: point_id for point_id, ids in runs.items() for run_id in ids}
    query = (
        select(RunScore.run_id, RunScore.name, RunScore.value, RunScore.scorer)
        .where(RunScore.run_id.in_(point_of))
        .order_by(RunScore.recorded_at, RunScore.id)
    )
    latest: dict[int, dict[str, dict[str, float]]] = {}  # by point, score name and run
    main: set[str] = set()
    for run_id, name, value, scorer in await session.execute(query):
        latest.setdefault(point_of[run_id], {}).setdefault(name, {})[run_id] = value
        if name == scorer:
            main.add(name)
    found: dict[int, _Scores] = {}
    for point_id, by_name in latest.items():
        spreads = {name: s for name, values in by_name.items() if (s := _spread(list(values.values()))) is not None}
        found[point_id] = _Scores(spreads, sorted(spreads, key=lambda name: (name not in main, name)))
    return found


async def _runtime_versions(session: AsyncSession, runs: Mapping[int, Sequence[str]]) -> dict[int, list[PointRuntime]]:
    point_of = {run_id: point_id for point_id, ids in runs.items() for run_id in ids}
    query = (
        select(Step.run_id, Step.harness, Step.harness_version, Step.served_model)
        .where(Step.run_id.in_(point_of), Step.harness.is_not(None))
        .distinct()
    )
    seen: dict[int, set[tuple[str | None, str | None, str | None]]] = {}
    for run_id, harness, version, model in await session.execute(query):
        seen.setdefault(point_of[run_id], set()).add((harness, version, model))
    return {
        point_id: [PointRuntime(harness=h, harness_version=v, served_model=m) for h, v, m in sorted(each, key=str)]
        for point_id, each in seen.items()
    }


def _point_out(
    point: BenchmarkPoint, runs: Sequence[Run], scores: _Scores, runtime_versions: list[PointRuntime]
) -> PointOut:
    """Aggregate the point's ended runs."""
    ended = [run for run in runs if run.status == RunStatus.FINISHED]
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
        run_list=[
            PointRun(
                id=run.id,
                status=run.status,
                outcome=run.outcome,
                cost_usd=float(run.cost_usd),
                machine_seconds=run.machine_seconds,
                created_at=run.created_at,
                config_version=run.config_version,
                fact_version=run.fact_version,
            )
            for run in runs
        ],
        cost_usd=_spread([float(run.cost_usd) for run in ended]),
        machine_seconds=_spread([run.machine_seconds for run in ended]),
        wall_seconds=_spread(walls),
        scores=scores.spreads,
        score_names=scores.names,
        runtime_versions=runtime_versions,
    )


async def points_out(session: AsyncSession, points: Sequence[BenchmarkPoint]) -> list[PointOut]:
    """Return each point with what its ended runs measured, in the order given."""
    if not points:
        return []
    runs = await point_runs(session, points)
    ended = {point_id: [r.id for r in each if r.status == RunStatus.FINISHED] for point_id, each in runs.items()}
    scores = await _scores(session, ended)
    versions = await _runtime_versions(session, ended)
    return [_point_out(p, runs[p.id], scores.get(p.id, _Scores()), versions.get(p.id, [])) for p in points]


async def task_points(
    session: AsyncSession, project_id: int, task_key: str, *, limit: int = MAX_POINTS
) -> list[PointOut]:
    """Return the benchmark task's `limit` newest points, comparisons included, oldest first."""
    query = (
        select(BenchmarkPoint)
        .where(BenchmarkPoint.project_id == project_id, BenchmarkPoint.task_key == task_key)
        .order_by(BenchmarkPoint.created_at.desc(), BenchmarkPoint.id.desc())
        .limit(limit)
    )
    return await points_out(session, list(await session.scalars(query))[::-1])


async def recent_points(
    session: AsyncSession, project_id: int, task_keys: Sequence[str], *, limit: int
) -> dict[str, list[PointOut]]:
    """Return each task's `limit` newest points with no variant forced, oldest first; a task with none is left out."""
    order = (BenchmarkPoint.created_at.desc(), BenchmarkPoint.id.desc())
    place = func.row_number().over(partition_by=BenchmarkPoint.task_key, order_by=order).label("place")
    newest = (
        select(BenchmarkPoint.id, place)
        .where(
            BenchmarkPoint.project_id == project_id,
            BenchmarkPoint.task_key.in_(task_keys),
            BenchmarkPoint.experiment.is_(None),
        )
        .subquery()
    )
    query = (
        select(BenchmarkPoint)
        .join(newest, newest.c.id == BenchmarkPoint.id)
        .where(newest.c.place <= limit)
        .order_by(BenchmarkPoint.created_at, BenchmarkPoint.id)
    )
    found: dict[str, list[PointOut]] = {}
    for point in await points_out(session, list(await session.scalars(query))):
        found.setdefault(point.task_key, []).append(point)
    return found
