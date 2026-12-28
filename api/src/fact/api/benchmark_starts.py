"""
Benchmark runs' starts (`docs/spec/benchmarks.md`, Benchmark runs; Background runs and slots).

A benchmark run is a dry run of a benchmark task through `start_task` (trigger `benchmark`), from the task's base
SHAs, fresh: no branch it shares, no handoff note, no instructions, no conversation, and the variant its comparison
forces (`FoundTask.forced`). The scorers its fill or comparison lists score it once it ended (`fact.api.scorer_waits`).

It is a *background run*: `start_next` starts one (`start_benchmark`) when no ready task waits, or on the start kept for
one (`fact.core.scheduler.BackgroundTurn`), one per call, after scoring runs, and never while a run asks for its slot
back. A benchmark task keeps one run at a time, as every task: its tasks run side by side and each task's runs in turn
(`run_ended` fills the pool again).

The comparisons' missing runs go first (`fact.api.comparison_steps.wanted_runs`): a new version's own points never hold
them back. Then the open fill's, in the fill's order, where what a person asked for (Run) comes before the timeline's
points (`benchmark_fills.fill`): one whose points are all full ends, and a point no longer of the current key (a version
made current since) is left as it is, never filled. A comparison's run is on the current key's point of its variant, the
default's on the ordinary one, which the timeline shows too. It is kept to its setup's pool, and waits while that one
takes no run; a fill's goes to a pool by priority.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from fact.api.background_waiting import first_free, live_tasks, missing_points
from fact.api.benchmark_config import config_now
from fact.api.benchmark_fills import Key, current_key, point_at
from fact.api.comparison_steps import WantedRun, busy_tasks, end_undeclared, settle, startable, wanted_runs
from fact.api.comparison_stop import stop_unneeded
from fact.api.dry_start import BenchmarkStart, DryStart
from fact.api.scoring_starts import start_scoring
from fact.api.start_task import RunStart, RunStarted, start_task
from fact.core.benchmarks import BenchmarkFill
from fact.core.comparisons import Comparison
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Project
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

log = get_logger(__name__)


@dataclass(frozen=True)
class _Next:
    project: str
    task_key: str
    dry: DryStart
    start: BenchmarkStart
    kept_pool: str | None = None  # the pool of the setup it runs, a comparison's


async def start_background(state: State, projects: Sequence[str]) -> RunStarted | None:
    """Start one background run of `projects` for `start_next`: a scoring run, else a benchmark run; None for none."""
    return await start_scoring(state, projects) or await start_benchmark(state, projects)


async def start_benchmark(state: State, projects: Sequence[str]) -> RunStarted | None:
    """Start one benchmark run of `projects`, a comparison's before an open fill's; None when none did."""
    async with state.sessions() as session:
        query = select(Project).where(Project.name.in_(projects)).order_by(Project.name)
        found = list(await session.scalars(query))
    for project in found:
        if (started := await _start_compared(state, project)) is not None:
            return started
    for project in found:
        async with state.sessions() as session:
            filled = await _next_filled(session, project)
        if filled is not None and (started := await _start(state, filled)) is not None:
            return started
    return None


async def _start_compared(state: State, project: Project) -> RunStarted | None:
    """Start the first run the project's comparisons miss that can start; end those it no longer declares."""
    async with state.sessions() as session:
        key = await current_key(session, project.id)
        wanted = await _wanted(session, project.id) if key is not None else []
        if key is None or not wanted:
            return None
        config = await config_now(state.settings, session, project.name)
        if config is None:
            return None
        await end_undeclared(session, project.id, config)
        wanted = await startable(session, project.name, config, await _wanted(session, project.id))
    for each in wanted:
        async with state.sessions() as session:
            following = await _next_compared(session, project, key, each, config.benchmarks.repetitions)
        started = await _start(state, following) if following is not None else None
        if started is not None:
            await stop_unneeded(state, each.comparison_id)  # it was stopped while the run started
            return started
    return None


async def _wanted(session: AsyncSession, project_id: int) -> list[WantedRun]:
    going = await settle(session, project_id)
    busy = await busy_tasks(session, {key for scope, _ in going.values() for key in scope.tasks})
    return wanted_runs(going, busy)


async def _next_compared(
    session: AsyncSession, project: Project, key: Key, wanted: WantedRun, repetitions: int
) -> _Next | None:
    """Return the start of a comparison's missing run, on the current key's point of its variant; commits."""
    row = await session.get(Comparison, wanted.comparison_id)
    base = (await live_tasks(session, project.id, wanted.task_key)).get(wanted.task_key)
    if row is None or row.ended_at is not None or base is None:
        return None
    forced = wanted.forced
    point = await point_at(session, project.id, wanted.task_key, key, repetitions=repetitions, forced=forced)
    start = BenchmarkStart(point.id, forced, tuple(row.scorers), row.id)
    await session.commit()
    return _Next(project.name, wanted.task_key, DryStart(base_sha=dict(base)), start, wanted.setup.pool)


async def _next_filled(session: AsyncSession, project: Project) -> _Next | None:
    """Return the fill's next run: a point still to fill whose task has no run going; ends a fill done."""
    missing = await missing_points(session, project)
    if missing is None:
        return None
    if not missing.points:
        await _end(session, missing.filling, project.name)
        return None
    point = await first_free(session, project.name, missing.points)
    if point is None:
        return None
    start = BenchmarkStart(point.id, scorers=tuple(missing.filling.scorers))
    return _Next(project.name, point.task_key, DryStart(base_sha=dict(missing.tasks[point.task_key])), start)


async def _end(session: AsyncSession, filling: BenchmarkFill, project: str) -> None:
    filling.ended_at = utcnow()
    await session.commit()
    log.info("benchmark_fill_ended", project=project, fill=filling.id, points=len(filling.points))


async def _start(state: State, each: _Next) -> RunStarted | None:
    body = RunStart(task_key=each.task_key, project=each.project)
    try:
        async with state.sessions() as session:
            started = await start_task(
                state, body, session, dry=each.dry, benchmark=each.start, kept_pool=each.kept_pool
            )
    except HTTPException as exc:  # refused (its project refused, a repository without a base, Temporal down)
        log.warning("benchmark_start_refused", task_key=each.task_key, project=each.project, detail=exc.detail)
        return None
    log.info("benchmark_run_started", task_key=each.task_key, project=each.project, run_id=started.run_id)
    return started
