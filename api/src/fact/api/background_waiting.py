"""
What background run waits in a project, read without starting anything (`docs/spec/scheduling.md`, Background runs).

The starts (`fact.api.scoring_starts`, `fact.api.benchmark_starts`) and the scheduler's preview read it here, so both
find the same run: a scoring run, then a comparison's, then what a person asked for of the open fill, then the
timeline's points.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from fact.api.benchmark_config import config_now
from fact.api.benchmark_fills import current_key, open_fill, still_fills
from fact.api.benchmark_points import is_full, point_runs
from fact.api.comparison_steps import WantedRun, busy_tasks, startable, still_going, undeclared, wanted_runs
from fact.api.failure_cap import held_runs
from fact.api.mirror.store import find
from fact.api.run_counts import run_histories
from fact.api.run_start import active_run_id
from fact.api.scorer_waits import waiting_runs
from fact.api.version_needs import task_needs
from fact.core.benchmarks import BenchmarkFill, BenchmarkPoint, BenchmarkTask
from fact.core.enums import RunTrigger
from fact.core.holds import NEEDS_HUMAN
from fact.core.models import Project
from fact.core.run_history import newest_counted, run_history_hold
from fact.core.scheduler import BackgroundRun
from fact.core.scorers import ScorerRow
from fact.core.settings import Settings
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

GOING = "a run in progress"  # `scoring_hold`: the scorer's task has a run, which holds nothing back for good


@dataclass(frozen=True)
class MissingPoints:
    filling: BenchmarkFill
    points: list[BenchmarkPoint]  # not full, in the order they run
    tasks: dict[str, dict[str, str]]  # each live benchmark task's base SHAs


async def next_background(settings: Settings, session: AsyncSession, project: str) -> BackgroundRun | None:
    """Return the background run `start_background` would start in `project`, for the preview: it writes nothing."""
    if (scoring := await _next_scoring(session, project, settings.concurrency.max_failed_runs)) is not None:
        return await _run(session, project, scoring, RunTrigger.SCORE)
    row = await session.scalar(select(Project).where(Project.name == project))
    if row is None:
        return None
    if (compared := await _next_compared(settings, session, row)) is not None:
        return await _run(session, project, compared.task_key, RunTrigger.BENCHMARK, compared.setup.pool)
    missing = await missing_points(session, row)
    found = await first_free(session, project, missing.points) if missing is not None else None
    return await _run(session, project, found.task_key, RunTrigger.BENCHMARK) if found is not None else None


async def _run(
    session: AsyncSession, project: str, key: str, trigger: RunTrigger, kept_pool: str | None = None
) -> BackgroundRun:
    """Return the task's background run, with the pool it keeps to and the harnesses it needs once its workflow is known."""
    row = await find(session, key)
    needs = await task_needs(session, project, [row]) if row is not None else {}
    return BackgroundRun(task_key=key, trigger=trigger, kept_pool=kept_pool, needs=needs.get(key, ()))


async def _next_compared(settings: Settings, session: AsyncSession, project: Project) -> WantedRun | None:
    """Return the first run the project's comparisons miss that can start, those it no longer declares left out."""
    if await current_key(session, project.id) is None:
        return None
    going = await still_going(session, project.id)
    config = await config_now(settings, session, project.name) if going else None
    if config is None:
        return None
    going = {each: found for each, found in going.items() if undeclared(found[0], config) is None}
    busy = await busy_tasks(session, {key for scope, _ in going.values() for key in scope.tasks})
    return next(iter(await startable(session, project.name, config, wanted_runs(going, busy))), None)


async def live_scorers(session: AsyncSession, projects: Sequence[str]) -> list[tuple[ScorerRow, str]]:
    """Return the scorers of `projects` with their project's name, in the order they are tried."""
    query = (
        select(ScorerRow, Project.name)
        .join(Project, Project.id == ScorerRow.project_id)
        .where(Project.name.in_(projects), ScorerRow.deleted_at.is_(None))
        .order_by(Project.name, ScorerRow.name)
    )
    return [(row[0], row[1]) for row in await session.execute(query)]


async def _next_scoring(session: AsyncSession, project: str, max_failed: int) -> str | None:
    """Return the scorer task whose scoring run `start_scoring` would start, starting nothing; None for none."""
    for scorer, name in await live_scorers(session, [project]):
        if not await scoring_hold(session, scorer, name, max_failed) and await waiting_runs(session, scorer, limit=1):
            return scorer.task_key
    return None


async def scoring_hold(session: AsyncSession, scorer: ScorerRow, project: str, max_failed: int) -> str:
    """Why the scorer's task takes no scoring run now, as `scheduler_refusal` holds every task; "" if it takes one."""
    if await active_run_id(session, project, scorer.task_key) is not None:
        return GOING
    history = (await run_histories(session, project, scorer.task_key)).get((project, scorer.task_key), [])
    offered, failed, hold = run_history_hold(history, max_failed)
    if not offered:
        return GOING
    last = newest_counted(history)
    if hold and last and last.run_id not in await held_runs(session, [last.run_id]):
        return f"failed {failed} runs in a row"
    task = await find(session, scorer.task_key)
    if task is not None and NEEDS_HUMAN.lower() in (label.lower() for label in task.labels):
        return f"carries {NEEDS_HUMAN}"
    return ""


async def missing_points(session: AsyncSession, project: Project) -> MissingPoints | None:
    """Return what the project's open fill has left to run, in the order it runs; None without a fill or a key."""
    filling = await open_fill(session, project.id)
    key = await current_key(session, project.id)
    if filling is None or key is None:
        return None
    query = select(BenchmarkPoint).where(BenchmarkPoint.id.in_(filling.points), BenchmarkPoint.experiment.is_(None))
    points = list(await session.scalars(query))
    tasks = await live_tasks(session, project.id)
    points = [p for p in points if still_fills(p, key) and p.task_key in tasks]
    runs = await point_runs(session, points)
    missing = [p for p in points if not is_full(p, runs[p.id])]
    place = {point_id: n for n, point_id in enumerate(filling.points)}
    missing.sort(key=lambda p: place[p.id])
    return MissingPoints(filling, missing, tasks)


async def first_free(session: AsyncSession, project: str, points: Sequence[BenchmarkPoint]) -> BenchmarkPoint | None:
    """Return the first of `points` whose task has no run going."""
    for point in points:
        if await active_run_id(session, project, point.task_key) is None:
            return point
    return None


async def live_tasks(session: AsyncSession, project_id: int, key: str | None = None) -> dict[str, dict[str, str]]:
    """Return the base SHAs of each of the project's benchmark tasks not deleted, or of `key` alone."""
    query = select(BenchmarkTask).where(BenchmarkTask.project_id == project_id, BenchmarkTask.deleted_at.is_(None))
    if key is not None:
        query = query.where(BenchmarkTask.task_key == key)
    return {task.task_key: task.base_sha for task in await session.scalars(query)}
