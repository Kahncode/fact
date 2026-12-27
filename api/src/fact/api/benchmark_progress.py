"""
Where a project's benchmark tasks stand: each one's state against the current key, and the going fill's progress.

A task's state is about its point of the *current key* (`fact.api.benchmark_fills.current_key`) with no variant forced:
`up_to_date` once that point is full and its runs ended, `running` while one of them goes, `waiting` when the open fill
will run it and none goes, `outdated` when it ran before but not (or not wholly) at the current key, `never_run` when
no run of it counts. What a comparison uses the task for is apart
(`fact.api.comparison_reads.using`), though its default's runs are ordinary ones. A task that is `up_to_date` has
nothing to run: a full point is never run again.
"""

from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum

from fact.api.benchmark_fills import Key, current_key, open_fill, still_fills
from fact.api.benchmark_points import PointOut, is_full, point_runs
from fact.core.benchmarks import BenchmarkFill, BenchmarkPoint, BenchmarkTask
from fact.core.enums import RunStatus
from fact.core.models import Run
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


class BenchmarkTaskState(StrEnum):
    NEVER_RUN = "never_run"
    WAITING = "waiting"
    RUNNING = "running"
    UP_TO_DATE = "up_to_date"
    OUTDATED = "outdated"


class TaskProgress(BaseModel):
    """A benchmark task's state, and how far its point of the current key is."""

    state: BenchmarkTaskState = BenchmarkTaskState.NEVER_RUN
    runs_ended: int = 0  # of the current key's point
    repetitions: int | None = None  # the runs that point holds; None: it has none yet


class FillProgress(BaseModel):
    """The project's fill still going: what asked for it and how far it is: the timeline's runs, no comparison's."""

    id: int
    triggers: list[str]  # `config`, `fact`, `drift`, `run`, in the order they asked
    started_at: datetime
    tasks: int  # the benchmark tasks it still runs
    runs_ended: int  # of `runs`
    runs: int  # the runs its points hold


async def _current(
    session: AsyncSession, project_id: int, key: Key | None, tasks: Sequence[str]
) -> list[BenchmarkPoint]:
    """Return each task's newest point of the current key with no variant forced."""
    if key is None or not tasks:
        return []
    query = (
        select(BenchmarkPoint)
        .where(
            BenchmarkPoint.project_id == project_id,
            BenchmarkPoint.task_key.in_(tasks),
            BenchmarkPoint.config_version == key.config_version,
            BenchmarkPoint.fact_version == key.fact_version,
            BenchmarkPoint.experiment.is_(None),
        )
        .order_by(BenchmarkPoint.id)
    )
    return list({point.task_key: point for point in await session.scalars(query)}.values())


def _state(point: BenchmarkPoint | None, runs: Sequence[Run], *, filling: bool, ran: bool) -> BenchmarkTaskState:
    if point is not None and any(run.status != RunStatus.FINISHED for run in runs):
        return BenchmarkTaskState.RUNNING
    if point is not None and is_full(point, runs):
        return BenchmarkTaskState.UP_TO_DATE
    if filling:
        return BenchmarkTaskState.WAITING
    return BenchmarkTaskState.OUTDATED if ran else BenchmarkTaskState.NEVER_RUN


async def tasks_progress(
    session: AsyncSession, project_id: int, recent: dict[str, list[PointOut]], tasks: Sequence[str]
) -> dict[str, TaskProgress]:
    """Return each task's progress; `recent` its newest points, by task (`recent_points`)."""
    points = await _current(session, project_id, await current_key(session, project_id), tasks)
    runs = await point_runs(session, points)
    opened = await open_fill(session, project_id)
    filling = set(opened.points) if opened is not None else set()
    by_task = {point.task_key: point for point in points}
    found: dict[str, TaskProgress] = {}
    for key in tasks:
        point = by_task.get(key)
        ran = runs[point.id] if point is not None else []
        found[key] = TaskProgress(
            state=_state(
                point,
                ran,
                filling=point is not None and point.id in filling,
                ran=any(each.run_list for each in recent.get(key, [])),
            ),
            runs_ended=sum(run.status == RunStatus.FINISHED for run in ran),
            repetitions=point.repetitions if point is not None else None,
        )
    return found


async def _filled(session: AsyncSession, filling: BenchmarkFill, key: Key) -> list[BenchmarkPoint]:
    """Return the fill's points it runs: those it still fills, of tasks not deleted."""
    query = (
        select(BenchmarkPoint)
        .join(BenchmarkTask, BenchmarkTask.task_key == BenchmarkPoint.task_key)
        .where(
            BenchmarkPoint.id.in_(filling.points),
            BenchmarkPoint.experiment.is_(None),
            BenchmarkTask.deleted_at.is_(None),
        )
    )
    return [point for point in await session.scalars(query) if still_fills(point, key)]


async def fill_progress(session: AsyncSession, project_id: int) -> FillProgress | None:
    """
    Return how far the project's newest fill is; None without one, or once its runs ended.

    A fill closes once its last run started (`fact.api.benchmark_starts`): it still shows while that run goes.
    """
    newest = select(BenchmarkFill).where(BenchmarkFill.project_id == project_id)
    filling = await session.scalar(newest.order_by(BenchmarkFill.id.desc()).limit(1))
    key = await current_key(session, project_id)
    if filling is None or key is None:
        return None
    points = await _filled(session, filling, key)
    runs = await point_runs(session, points)
    ended = {p.id: sum(run.status == RunStatus.FINISHED for run in runs[p.id]) for p in points}
    left = [p for p in points if ended[p.id] < p.repetitions]
    going = any(run.status != RunStatus.FINISHED for p in left for run in runs[p.id])
    if not left or (filling.ended_at is not None and not going):
        return None
    return FillProgress(
        id=filling.id,
        triggers=filling.triggers,
        started_at=filling.started_at,
        tasks=len({p.task_key for p in left}),
        runs_ended=sum(min(ended[p.id], p.repetitions) for p in points),
        runs=sum(p.repetitions for p in points),
    )
