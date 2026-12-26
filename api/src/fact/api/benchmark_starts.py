"""
Benchmark runs' starts (`docs/spec/benchmarks.md`, Benchmarks; Background runs and slots).

A benchmark run is a dry run of a benchmark task through `start_task` (trigger `benchmark`), from the task's base
SHAs, fresh: no branch it shares, no handoff note, no instructions, no conversation, and the variant its point forces
(`FoundTask.forced`). The scorers its fill lists score it once it ended (`fact.api.scorer_waits`).

It is a *background run*: `start_next` starts one (`start_benchmark`) when no ready task waits, or on the start kept for
one (`fact.core.scheduler.BackgroundTurn`), one per call, after scoring runs, and never while a run asks for its slot
back. A benchmark task keeps one run at a time, as every
task: a fill runs its tasks side by side and each task's repetitions in turn (`run_ended` fills the pool again). A
fill whose points are all full ends; a point no longer of the current key (a version made current since) is left as
it is, never filled, but a comparison's, which goes on (`still_fills`).

A comparison goes before the other points, its variants in turn (the one with the fewest runs next): a new version's
own points never hold it back, and a version that changes meanwhile falls on every variant alike. The others go in the
fill's order, where what a person asked for (Run) comes before the timeline's points (`benchmark_fills.fill`).
"""

from collections.abc import Sequence
from dataclasses import dataclass

from fact.api.background_waiting import first_free, missing_points
from fact.api.dry_start import BenchmarkStart, DryStart
from fact.api.routers.run_start import RunStart, RunStarted, start_task
from fact.api.scoring_starts import start_scoring
from fact.core.benchmarks import BenchmarkFill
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


async def start_background(state: State, projects: Sequence[str]) -> RunStarted | None:
    """Start one background run of `projects` for `start_next`: a scoring run, else a benchmark run; None for none."""
    return await start_scoring(state, projects) or await start_benchmark(state, projects)


async def start_benchmark(state: State, projects: Sequence[str]) -> RunStarted | None:
    """Start one benchmark run of an open fill of `projects`; None when none did."""
    async with state.sessions() as session:
        query = select(Project).where(Project.name.in_(projects)).order_by(Project.name)
        found = list(await session.scalars(query))
        wanted = [each for project in found if (each := await _next_run(session, project)) is not None]
    for each in wanted:
        started = await _start(state, each)
        if started is not None:
            return started
    return None


async def _next_run(session: AsyncSession, project: Project) -> _Next | None:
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
    start = BenchmarkStart(point.id, point.forced, tuple(missing.filling.scorers))
    return _Next(project.name, point.task_key, DryStart(base_sha=dict(missing.tasks[point.task_key])), start)


async def _end(session: AsyncSession, filling: BenchmarkFill, project: str) -> None:
    filling.ended_at = utcnow()
    await session.commit()
    log.info("benchmark_fill_ended", project=project, fill=filling.id, points=len(filling.points))


async def _start(state: State, each: _Next) -> RunStarted | None:
    body = RunStart(task_key=each.task_key, project=each.project)
    try:
        async with state.sessions() as session:
            started = await start_task(state, body, session, dry=each.dry, benchmark=each.start)
    except HTTPException as exc:  # refused (its project refused, a repository without a base, Temporal down)
        log.warning("benchmark_start_refused", task_key=each.task_key, project=each.project, detail=exc.detail)
        return None
    log.info("benchmark_run_started", task_key=each.task_key, project=each.project, run_id=started.run_id)
    return started
