"""Why a waiting comparison waits, read as `start_next` would find it, starting nothing (`fact.api.comparison_reads`)."""

from dataclasses import dataclass

from fact.api.candidates import CANDIDATES, candidates
from fact.api.comparison_schemas import ComparisonWait
from fact.api.pools import project_member
from fact.api.run_start import ACTIVE_STATUSES
from fact.core.comparisons import Comparison
from fact.core.enums import RunTrigger
from fact.core.models import Project, Run
from fact.core.settings import Settings
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

BACKGROUND = (RunTrigger.SCORE, RunTrigger.BENCHMARK)


@dataclass(frozen=True)
class Waiting:
    reason: ComparisonWait | None = None  # None: nothing fact knows of holds it
    ready_tasks: int = 0
    more_ready: bool = False  # `ready_tasks` is where the count stops: there may be more
    ahead: int = 0  # older comparisons still going: their runs start first


async def waiting_of(settings: Settings, session: AsyncSession, project: Project, row: Comparison) -> Waiting:
    """Say why the project starts none of the waiting comparison's runs, and what goes before it."""
    member = await project_member(settings, session, project.name)
    if member is None:
        return Waiting()
    older = select(func.count(Comparison.id)).where(
        Comparison.project_id == project.id, Comparison.ended_at.is_(None), Comparison.id < row.id
    )
    ahead = await session.scalar(older) or 0
    if member.paused:
        return Waiting(ComparisonWait.PAUSED, ahead=ahead)
    if ready := await candidates(settings, session, member):
        return Waiting(ComparisonWait.READY_TASKS, len(ready), len(ready) >= CANDIDATES, ahead)
    going = select(Run.id).where(
        Run.project_id == project.id, Run.status.in_(ACTIVE_STATUSES), Run.trigger.in_(BACKGROUND)
    )
    busy = await session.scalar(going.limit(1)) is not None
    return Waiting(ComparisonWait.BACKGROUND_RUNS if busy else None, ahead=ahead)
