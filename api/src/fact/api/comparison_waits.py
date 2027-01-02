"""Why a waiting comparison waits, read as `start_next` would find it, starting nothing (`fact.api.comparison_reads`)."""

from collections.abc import Sequence
from dataclasses import dataclass

from fact.api.candidates import CANDIDATES, candidates
from fact.api.comparison_schemas import ComparisonWait
from fact.api.comparison_steps import WantedRun, wanted_needs
from fact.api.pool_loads import pool_loads
from fact.api.pools import project_member
from fact.core.comparisons import Comparison
from fact.core.enums import OPEN_RUN_STATUSES, RunTrigger
from fact.core.harness_needs import Needs
from fact.core.models import Project, Run
from fact.core.pool_choice import pause_for, serves
from fact.core.pools import RunnerPoolSettings
from fact.core.scheduler import PoolLoad
from fact.core.settings import Settings
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

BACKGROUND = (RunTrigger.SCORE, RunTrigger.BENCHMARK)


@dataclass(frozen=True)
class Waiting:
    reason: ComparisonWait | None = None  # None: nothing fact knows of holds it
    pool: str | None = None  # the key of the pool that holds it, when one does
    ready_tasks: int = 0
    more_ready: bool = False  # `ready_tasks` is where the count stops: there may be more
    ahead: int = 0  # older comparisons still going: their runs start first


async def _pool_wait(
    session: AsyncSession, project: str, declared: Sequence[RunnerPoolSettings], following: Sequence[WantedRun]
) -> tuple[ComparisonWait, str] | None:
    """Return why no pool of the `following` runs takes one until a person or a reset acts, and the first such pool."""
    needs = await wanted_needs(session, project, following)
    asked = {(each.setup.pool, needs.get(each.task_key, ())) for each in following}
    waits = [
        _wait(load, needed)
        for load in await pool_loads(session, declared)
        for pool, needed in asked
        if pool == load.pool
    ]
    held = [wait for wait in waits if wait is not None]
    return held[0] if held and len(held) == len(waits) else None


def _wait(load: PoolLoad, needs: Needs) -> tuple[ComparisonWait, str] | None:
    """Return why the pool takes none of its setup's runs; each is kept to it."""
    if pause_for(load, needs, kept=True) is not None:
        return ComparisonWait.POOL_PAUSED, load.pool
    return None if serves(load) else (ComparisonWait.NO_RUNNER, load.pool)


async def waiting_of(
    settings: Settings, session: AsyncSession, project: Project, row: Comparison, following: Sequence[WantedRun]
) -> Waiting:
    """Say why the project starts none of the waiting comparison's `following` runs, and what goes before it."""
    member = await project_member(settings, session, project.name)
    if member is None:
        return Waiting()
    older = select(func.count(Comparison.id)).where(
        Comparison.project_id == project.id, Comparison.ended_at.is_(None), Comparison.id < row.id
    )
    ahead = await session.scalar(older) or 0
    if member.paused:
        return Waiting(ComparisonWait.PAUSED, ahead=ahead)
    if (held := await _pool_wait(session, project.name, member.pools, following)) is not None:
        return Waiting(held[0], held[1], ahead=ahead)
    if ready := await candidates(settings, session, member):
        return Waiting(ComparisonWait.READY_TASKS, None, len(ready), len(ready) >= CANDIDATES, ahead)
    going = select(Run.id).where(
        Run.project_id == project.id, Run.status.in_(OPEN_RUN_STATUSES), Run.trigger.in_(BACKGROUND)
    )
    busy = await session.scalar(going.limit(1)) is not None
    return Waiting(ComparisonWait.BACKGROUND_RUNS if busy else None, ahead=ahead)
