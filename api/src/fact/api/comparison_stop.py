"""
Stop comparison (`docs/spec/benchmarks.md`, Stopping): nothing more starts, and its runs in progress are stopped.

`stop_unneeded` cancels, as a person's Stop of a run does, each run in progress that counts for an ended comparison and
that nothing else needs. Something does when another comparison still going counts it, when a fill started it, or when
the open fill counts on it for a point of the timeline. It reads what goes now, so asking again is safe: a run whose
cancel failed is asked again, one that ended is left.

A start that was under way as the person stopped the comparison asks too, once its run started
(`fact.api.benchmark_starts`): the stop is committed before it reads the runs, so one of the two sees the run.
"""

from fact.api.benchmark_fills import current_key, open_fill, still_fills
from fact.api.benchmark_points import point_runs
from fact.api.comparison_runs import Scope, counted_runs, open_scopes, scope_of, tasks_of
from fact.api.temporal import run_client
from fact.core.benchmarks import BenchmarkPoint, BenchmarkRun
from fact.core.comparisons import Comparison, ComparisonEnding
from fact.core.logging import get_logger
from fact.core.models import Run
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State
from temporalio.service import RPCError, RPCStatusCode

log = get_logger(__name__)

REASON = "its comparison was stopped"


async def stop_unneeded(state: State, comparison_id: int) -> list[str]:
    """Cancel the runs only this comparison needs, if a person stopped it; return them. `RPCError` when Temporal fails."""
    async with state.sessions() as session:
        row = await session.get(Comparison, comparison_id)
        if row is None or row.ending != ComparisonEnding.STOPPED:
            return []
        scope = scope_of(row, (await tasks_of(session, [row.id]))[row.id])
        runs = [await session.get_one(Run, run_id) for run_id in await _unneeded(session, scope)]
        for run in runs:
            client = await run_client(state.temporal, session, run)
            try:
                await client.get_workflow_handle(run.workflow_id).cancel(reason=REASON)
            except RPCError as exc:
                if exc.status != RPCStatusCode.NOT_FOUND:
                    raise
                # not started yet, and its start asks again, or gone, and the sync records its end
                log.info("comparison_run_not_in_temporal", run_id=run.id, error=str(exc))
            log.info("run_stopped", run_id=run.id, reason=REASON, comparison=comparison_id)
        return [run.id for run in runs]


async def _unneeded(session: AsyncSession, scope: Scope) -> list[str]:
    """Return the ids of the scope's runs in progress that nothing else needs."""
    going = {run.run_id for run in await counted_runs(session, [scope]) if not run.ended}
    if not going:
        return []
    others = list((await open_scopes(session, scope.project_id)).values())
    going -= {run.run_id for run in await counted_runs(session, others)}
    started = select(BenchmarkRun).where(BenchmarkRun.run_id.in_(going), BenchmarkRun.comparison_id.is_not(None))
    own = {run.run_id: run.point_id for run in await session.scalars(started)}
    return sorted(own.keys() - await _on_the_timeline(session, scope.project_id, own))


async def _on_the_timeline(session: AsyncSession, project_id: int, runs: dict[str, int]) -> set[str]:
    """Return those of `runs` (their points by id) the open fill would have to run again: without them it misses one."""
    filling, key = await open_fill(session, project_id), await current_key(session, project_id)
    if filling is None or key is None:
        return set()
    wanted = set(runs.values()) & set(filling.points)
    query = select(BenchmarkPoint).where(BenchmarkPoint.id.in_(wanted), BenchmarkPoint.experiment.is_(None))
    points = [point for point in await session.scalars(query) if still_fills(point, key)]
    counted = await point_runs(session, points)
    short = {point.id for point in points if len(counted[point.id]) <= point.repetitions}
    return {run_id for run_id, point_id in runs.items() if point_id in short}
