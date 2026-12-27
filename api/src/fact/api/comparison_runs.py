"""
Which runs count for a comparison (`fact.core.comparisons`): found through what they ran, never stored.

A comparison's *arms* are its variants and the default. A benchmark run is of an arm when that variant of the
comparison's experiment was forced on it; the default's are the task's ordinary benchmark runs, and those another
experiment's default was forced on, which is the same setup. It counts for the comparison when:

- it was made after the comparison started, whatever version it ran (the one current then), and before it ended; or
- it was made before, and ran the version current when the comparison started: a run already done is not paid twice.

Of each task and arm the oldest `runs_each` count, those still going included, so nothing starts more than it needs,
and two comparisons of the same task and variant find the same runs. A run that ended `stopped` (by a person, or lost)
counts nowhere, so another takes its place. A run that *reached* the experiment recorded an exposure to it.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fact.api.counted_runs import counts_as_run
from fact.core.benchmarks import BenchmarkPoint, BenchmarkRun
from fact.core.comparisons import Comparison, ComparisonTask
from fact.core.enums import RunOutcome, RunStatus, RunTrigger
from fact.core.experiments import DEFAULT_VARIANT
from fact.core.exposures import RunExposure
from fact.core.models import Run
from sqlalchemy import (
    ColumnElement,
    CompoundSelect,
    Select,
    and_,
    case,
    exists,
    func,
    literal,
    or_,
    select,
    union_all,
)
from sqlalchemy.ext.asyncio import AsyncSession

_ARM = case(
    (or_(Run.forced_experiment.is_(None), Run.forced_variant == DEFAULT_VARIANT), DEFAULT_VARIANT),
    else_=Run.forced_variant,
)
_COUNTS = Run.outcome.is_distinct_from(RunOutcome.STOPPED)


@dataclass(frozen=True)
class Scope:
    """What a comparison's runs are found by: one that started, or one a preview asks about (`id` 0)."""

    id: int
    project_id: int
    experiment: str
    variants: tuple[str, ...]
    tasks: tuple[str, ...]  # those it still counts, in order
    runs_each: int
    config_version: str
    fact_version: str
    started_at: datetime
    ended_at: datetime | None = None

    @property
    def arms(self) -> tuple[str, ...]:
        """Its variants, then the default: the order its runs take turns in."""
        return (*self.variants, DEFAULT_VARIANT)

    @property
    def total(self) -> int:
        return len(self.tasks) * len(self.arms) * self.runs_each


@dataclass(frozen=True)
class CountedRun:
    scope_id: int
    run_id: str
    task_key: str
    arm: str
    status: str
    outcome: str | None
    reached: bool  # it was exposed to the experiment

    @property
    def ended(self) -> bool:
        return self.status == RunStatus.FINISHED

    @property
    def succeeded(self) -> bool:
        return self.outcome == RunOutcome.SUCCEEDED


def scope_of(row: Comparison, tasks: Sequence[ComparisonTask], *, whole: bool = False) -> Scope:
    """Return the comparison's scope over its tasks not left out; `whole`, over every one."""
    return Scope(
        id=row.id,
        project_id=row.project_id,
        experiment=row.experiment,
        variants=tuple(row.variants),
        tasks=tuple(task.task_key for task in tasks if whole or task.left_out is None),
        runs_each=row.runs_each,
        config_version=row.config_version,
        fact_version=row.fact_version,
        started_at=row.started_at,
        ended_at=row.ended_at,
    )


async def tasks_of(session: AsyncSession, comparison_ids: Sequence[int]) -> dict[int, list[ComparisonTask]]:
    """Return each comparison's tasks, in order."""
    found: dict[int, list[ComparisonTask]] = {each: [] for each in comparison_ids}
    query = select(ComparisonTask).where(ComparisonTask.comparison_id.in_(comparison_ids)).order_by(ComparisonTask.id)
    for task in await session.scalars(query):
        found[task.comparison_id].append(task)
    return found


async def scope_by_id(session: AsyncSession, comparison_id: int) -> Scope:
    """Return the comparison's scope over its tasks not left out."""
    row = await session.get_one(Comparison, comparison_id)
    return scope_of(row, (await tasks_of(session, [row.id]))[row.id])


async def open_scopes(session: AsyncSession, project_id: int) -> dict[int, Scope]:
    """Return the scope of each comparison of the project still going, by id, the oldest first."""
    query = select(Comparison).where(Comparison.project_id == project_id, Comparison.ended_at.is_(None))
    rows = list(await session.scalars(query.order_by(Comparison.id)))
    tasks = await tasks_of(session, [row.id for row in rows])
    return {row.id: scope_of(row, tasks[row.id]) for row in rows}


def _of_scope(scope: Scope) -> ColumnElement[bool]:
    """Match the benchmark runs of the scope's tasks and arms, made while its comparison went or at its version."""
    forced = and_(Run.forced_experiment == scope.experiment, Run.forced_variant.in_(scope.variants))
    same_version = and_(  # a run whose worker has not said yet has its point's
        func.coalesce(Run.config_version, BenchmarkPoint.config_version) == scope.config_version,
        func.coalesce(Run.fact_version, BenchmarkPoint.fact_version) == scope.fact_version,
    )
    found = and_(
        Run.project_id == scope.project_id,
        Run.task_key.in_(scope.tasks),
        Run.trigger == RunTrigger.BENCHMARK,
        counts_as_run(),
        or_(_ARM == DEFAULT_VARIANT, forced),
        or_(Run.created_at >= scope.started_at, same_version),
    )
    return found if scope.ended_at is None else and_(found, Run.created_at <= scope.ended_at)


def _placed(scope: Scope, *where: ColumnElement[bool]) -> Select[int, str, Any, Any]:
    """Select the scope's runs matching `where`, each with its arm and its place among those of its task and arm."""
    place = func.row_number().over(partition_by=(Run.task_key, _ARM), order_by=(Run.created_at, Run.id))
    return (
        select(literal(scope.id).label("scope_id"), Run.id.label("run_id"), _ARM.label("arm"), place.label("place"))
        .join(BenchmarkRun, BenchmarkRun.run_id == Run.id)
        .join(BenchmarkPoint, BenchmarkPoint.id == BenchmarkRun.point_id)
        .where(_of_scope(scope), *where)
    )


def counted_ids(scope: Scope) -> Select[Any, Any, Any]:
    """Select the runs that count for the scope: `scope_id`, `run_id` and `arm`."""
    placed = _placed(scope, _COUNTS).subquery()
    return select(placed.c.scope_id, placed.c.run_id, placed.c.arm).where(placed.c.place <= scope.runs_each)


async def counted_runs(session: AsyncSession, scopes: Sequence[Scope]) -> list[CountedRun]:
    """Return the runs that count for each scope, oldest first; one that serves several is there for each."""
    if not scopes:
        return []
    counted = union_all(*(counted_ids(scope) for scope in scopes)).subquery()
    experiments = case({scope.id: scope.experiment for scope in scopes}, value=counted.c.scope_id)
    reached = exists().where(RunExposure.run_id == Run.id, RunExposure.experiment == experiments)
    query = (
        select(counted.c.scope_id, Run.id, Run.task_key, counted.c.arm, Run.status, Run.outcome, reached)
        .join(Run, Run.id == counted.c.run_id)
        .order_by(Run.created_at, Run.id)
    )
    return [CountedRun(*row) for row in await session.execute(query)]


@dataclass(frozen=True)
class Progress:
    ended: int = 0
    going: int = 0


async def progress_of(session: AsyncSession, scopes: Sequence[Scope]) -> dict[int, Progress]:
    """Return how many of each scope's runs ended and how many go, counted in the database."""
    if not scopes:
        return {}
    counted = union_all(*(counted_ids(scope) for scope in scopes)).subquery()
    ended = func.count().filter(Run.status == RunStatus.FINISHED)
    query = (
        select(counted.c.scope_id, ended, func.count())
        .join(Run, Run.id == counted.c.run_id)
        .group_by(counted.c.scope_id)
    )
    found = {scope_id: Progress(done, made - done) for scope_id, done, made in await session.execute(query)}
    return {scope.id: found.get(scope.id, Progress()) for scope in scopes}


def listed_ids(scope: Scope) -> CompoundSelect[Any, Any, Any]:
    """Select the runs a comparison lists: those that count, and those stopped since it started."""
    stopped = _placed(scope, ~_COUNTS, Run.created_at >= scope.started_at).subquery()
    return union_all(counted_ids(scope), select(stopped.c.scope_id, stopped.c.run_id, stopped.c.arm))


def unreached(runs: Sequence[CountedRun]) -> set[str]:
    """Return the tasks one of whose runs succeeded without reaching the experiment's code."""
    return {run.task_key for run in runs if run.succeeded and not run.reached}
