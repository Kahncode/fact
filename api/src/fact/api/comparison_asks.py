"""
Starting a comparison (`docs/spec/benchmarks.md`, Comparisons): what it refuses, what it would run, and its rows.

A preview and a start read the same scope (`fact.api.comparison_runs`), so they give the same numbers. A comparison
that overlaps another is never refused: what to pay for is the person's choice, and they share their runs.
"""

from collections import Counter
from dataclasses import dataclass
from typing import NoReturn

from fact.api.benchmark_fills import current_key
from fact.api.comparison_runs import Scope, counted_runs, unreached
from fact.api.comparison_schemas import ComparisonAsk, ComparisonPreview, LeftOutTask, TaskRunsDone
from fact.api.comparison_steps import UNREACHED
from fact.core.benchmarks import BenchmarksConfig, BenchmarkTask
from fact.core.comparisons import Comparison, ComparisonTask
from fact.core.enums import RunOutcome, RunStatus, RunTrigger
from fact.core.experiments import DEFAULT_VARIANT, ExperimentConfig
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run
from fact.core.project_config import ProjectConfig, project_pools
from fact.core.setups import Setup
from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

MIN_SETUPS = 2


@dataclass(frozen=True)
class Asked:
    """A comparison a person may start: its scope as of now, and the benchmark settings it takes."""

    scope: Scope
    benchmarks: BenchmarksConfig


def _refuse(detail: str) -> NoReturn:
    raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)


async def asked(session: AsyncSession, project: Project, config: ProjectConfig, ask: ComparisonAsk) -> Asked:
    """Check what a person asks to compare; refused with the reason (404, 409 or 422)."""
    setups = _setups(project, config, ask)
    tasks = tuple(dict.fromkeys(ask.tasks))
    if not tasks:
        _refuse("Choose at least one benchmark task")
    query = select(BenchmarkTask.task_key).where(BenchmarkTask.project_id == project.id)
    known = set(
        await session.scalars(query.where(BenchmarkTask.task_key.in_(tasks), BenchmarkTask.deleted_at.is_(None)))
    )
    if unknown := [key for key in tasks if key not in known]:
        _refuse(f"{unknown[0]} is not a benchmark task of project {project.name}")
    key = await current_key(session, project.id)
    if key is None:
        detail = f"Project {project.name} has no version made current yet: a comparison has nothing to run"
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    scope = Scope(
        id=0,
        project_id=project.id,
        experiment=ask.experiment or "",
        setups=setups,
        reference=ask.reference if ask.reference is not None else _reference(setups),
        tasks=tasks,
        runs_each=ask.runs_each or config.benchmarks.repetitions,
        config_version=key.config_version,
        fact_version=key.fact_version,
        started_at=utcnow(),
    )
    return Asked(scope, config.benchmarks)


def _setups(project: Project, config: ProjectConfig, ask: ComparisonAsk) -> tuple[Setup, ...]:
    """Check the setups asked for, and which one is the reference."""
    declared = config.experiments.get(ask.experiment) if ask.experiment is not None else None
    if ask.experiment is not None and declared is None:
        detail = f"Project {project.name} declares no experiment {ask.experiment}"
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail)
    setups = tuple(ask.setups)
    pools = [pool.name for pool in project_pools(project.name, config)]
    for setup in setups:
        if setup.pool not in pools:
            _refuse(f"Project {project.name} has no runner pool {setup.pool}: {', '.join(pools)}")
        if setup.variant != DEFAULT_VARIANT:
            _check_variant(setup.variant, ask.experiment, declared)
    if len(setups) < MIN_SETUPS:
        _refuse("Choose at least two setups to compare")
    if len(set(setups)) != len(setups):
        _refuse("Two setups are the same: change the variant or the pool of one")
    if declared is not None and all(setup.variant == DEFAULT_VARIANT for setup in setups):
        _refuse(f"No setup is a variant of {ask.experiment}: choose one, or compare the pools with no experiment")
    if ask.reference is not None and ask.reference >= len(setups):
        _refuse("The reference is none of the setups")
    return setups


def _check_variant(variant: str, experiment: str | None, declared: ExperimentConfig | None) -> None:
    if declared is None:
        _refuse(f"Choose the experiment {variant} is a variant of")
    if variant not in declared.variants:
        _refuse(f"Experiment {experiment} has no variant {variant}: {', '.join(declared.variants)}")


def _reference(setups: tuple[Setup, ...]) -> int:
    """Return the reference no one picked: the default when it is there, else the first setup."""
    return next((n for n, setup in enumerate(setups) if setup.variant == DEFAULT_VARIANT), 0)


async def preview(session: AsyncSession, scope: Scope) -> ComparisonPreview:
    """Say what starting `scope` now would run."""
    runs = await counted_runs(session, [scope])
    out = unreached(runs)
    kept = [key for key in scope.tasks if key not in out]
    counted = [run for run in runs if run.task_key in kept]
    each = len(scope.arms) * scope.runs_each
    made = Counter(run.task_key for run in counted)
    left = {key: each - made[key] for key in kept}
    done = Counter(run.task_key for run in counted if run.ended)
    return ComparisonPreview(
        runs_each=scope.runs_each,
        runs=len(kept) * each,
        runs_ended=done.total(),
        runs_going=len(counted) - done.total(),
        runs_left=sum(left.values()),
        estimated_cost_usd=await _estimate(session, scope.project_id, left),
        left_out=[LeftOutTask(key=key, reason=UNREACHED) for key in scope.tasks if key in out],
        tasks_done=[TaskRunsDone(key=key, runs_ended=done[key]) for key in kept],
    )


async def _estimate(session: AsyncSession, project_id: int, left: dict[str, int]) -> float | None:
    """Return what the runs left cost, each at its task's average; None when no task has a run of known cost."""
    query = (
        select(Run.task_key, func.avg(Run.cost_usd))
        .where(
            Run.project_id == project_id,
            Run.task_key.in_(left),
            Run.trigger == RunTrigger.BENCHMARK,
            Run.status == RunStatus.FINISHED,
            Run.started_at.is_not(None),
            Run.outcome.is_distinct_from(RunOutcome.STOPPED),
            Run.cost_unknown_steps == 0,
        )
        .group_by(Run.task_key)
    )
    averages = {key: float(average) for key, average in await session.execute(query)}
    if not averages:
        return None
    others = sum(averages.values()) / len(averages)
    return sum(count * averages.get(key, others) for key, count in left.items())


async def start(session: AsyncSession, wanted: Asked, user: int | None) -> Comparison:
    """Record the comparison `user` starts; the caller commits."""
    scope = wanted.scope
    row = Comparison(
        project_id=scope.project_id,
        experiment=scope.experiment,
        variants=[setup.variant for setup in scope.setups],
        pools=[setup.pool for setup in scope.setups],
        reference=scope.reference,
        runs_each=scope.runs_each,
        scorers=list(wanted.benchmarks.scorers),
        config_version=scope.config_version,
        fact_version=scope.fact_version,
        started_by_user=user,
        started_at=scope.started_at,
    )
    session.add(row)
    await session.flush()
    session.add_all([ComparisonTask(comparison_id=row.id, task_key=key) for key in scope.tasks])
    return row
