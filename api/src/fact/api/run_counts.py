"""
The runs the scheduler counts: run histories, active runs, slots held and the runs asking for one.

Each task's run history, the tasks with a run in progress, the active runs per project, the slots each holds against its pool's cap, and the runs
asking for a slot.
"""

from collections import defaultdict
from collections.abc import Collection

from fact.api.run_start import counts_as_run
from fact.core.enums import RunEndCause, RunOutcome, RunStatus, RunTrigger
from fact.core.models import Project, Run
from fact.core.run_history import RunRecord
from fact.core.scheduler import SlotRequest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

ACTIVE = (RunStatus.QUEUED, RunStatus.RUNNING, RunStatus.WAITING)


def _record(run_id: str, status: str, outcome: str | None, trigger: str, cause: str | None) -> RunRecord:
    return RunRecord(
        status=RunStatus(status),
        outcome=RunOutcome(outcome) if outcome else None,
        trigger=RunTrigger(trigger),
        run_id=run_id,
        code_error=cause == RunEndCause.CODE_ERROR,
    )


async def run_histories(
    session: AsyncSession,
    project: str | None = None,
    task_key: str | None = None,
    *,
    keys: Collection[str] | None = None,
) -> dict[tuple[str, str], list[RunRecord]]:
    """Read the counted runs of every task (or one, or those of `keys`), newest first, by (project, task key)."""
    if keys is not None and not keys:
        return {}
    cause = Run.end["cause"].as_string()  # that alone: never the whole end
    query = (
        select(Project.name, Run.task_key, Run.id, Run.status, Run.outcome, Run.trigger, cause)
        .join(Project, Project.id == Run.project_id)
        .where(counts_as_run())
        .order_by(Run.created_at.desc(), Run.id.desc())
    )
    if project is not None and task_key is not None:
        query = query.where(Project.name == project, Run.task_key == task_key)
    if keys is not None:
        query = query.where(Run.task_key.in_(sorted(keys)))
    histories: dict[tuple[str, str], list[RunRecord]] = defaultdict(list)
    for name, key, run_id, status, outcome, trigger, end in (await session.execute(query)).all():
        histories[name, key].append(_record(run_id, status, outcome, trigger, end))
    return histories


async def active_by_project(session: AsyncSession) -> dict[str, int]:
    query = (
        select(Project.name, func.count(Run.id))
        .join(Project, Project.id == Run.project_id)
        .where(Run.status.in_(ACTIVE))
        .group_by(Project.name)
    )
    return {name: int(count) for name, count in (await session.execute(query)).all()}


async def running_tasks(session: AsyncSession) -> set[str]:
    """Return the keys, lowercased, of the tasks with a run in progress (queued, running or waiting)."""
    query = select(func.lower(Run.task_key)).where(Run.status.in_(ACTIVE)).distinct()
    return set(await session.scalars(query))


async def held_by_project(session: AsyncSession) -> dict[str, int]:
    """Count the runs holding a slot per project: what a pool's `max_concurrent_runs` counts."""
    query = (
        select(Project.name, func.count(Run.id))
        .join(Project, Project.id == Run.project_id)
        .where(Run.holds_slot.is_(True))
        .group_by(Project.name)
    )
    return {name: int(count) for name, count in (await session.execute(query)).all()}


async def slot_requests(session: AsyncSession, projects: list[str] | None = None) -> list[SlotRequest]:
    """Return the runs asking for a slot (of `projects`, or every one), oldest first."""
    query = (
        select(Run.id, Project.name, Run.task_key, Run.wants_slot_at, Run.trigger)
        .join(Project, Project.id == Run.project_id)
        .where(Run.wants_slot_at.is_not(None), Run.holds_slot.is_(False), Run.status != RunStatus.FINISHED)
        .order_by(Run.wants_slot_at, Run.id)
    )
    if projects is not None:
        query = query.where(Project.name.in_(projects))
    rows = (await session.execute(query)).all()
    return [
        SlotRequest(run_id=r, project=p, task_key=k, asked_at=at, restart=trigger == RunTrigger.RESTART)
        for r, p, k, at, trigger in rows
    ]
