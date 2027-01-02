"""
The runs the scheduler counts: run histories, active runs, slots held and the runs asking for one.

Each task's run history, the tasks with a work run in progress, the active runs per project and per pool, the slots held of each pool against its
cap, the runs asking for a slot, and whether the project's next start is a background run's.
"""

from collections import defaultdict
from collections.abc import Collection, Sequence
from itertools import takewhile

from fact.api.counted_runs import counts_as_run
from fact.api.version_needs import RunVersion, kept_session, needs_of, with_session
from fact.core.enums import OPEN_RUN_STATUSES, RunEndCause, RunOutcome, RunStatus, RunTrigger, StartedBy
from fact.core.models import Project, Run
from fact.core.run_history import RunRecord
from fact.core.scheduler import KEPT_EVERY, BackgroundTurn, SlotRequest
from sqlalchemy import ColumnElement, NotNullable, func, select
from sqlalchemy.ext.asyncio import AsyncSession

BACKGROUND = (RunTrigger.SCORE, RunTrigger.BENCHMARK)  # the background runs' triggers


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
    """Count the active runs (queued, running or waiting) per project."""
    query = (
        select(Project.name, func.count(Run.id))
        .join(Project, Project.id == Run.project_id)
        .where(Run.status.in_(OPEN_RUN_STATUSES))
        .group_by(Project.name)
    )
    return {name: int(count) for name, count in (await session.execute(query)).all()}


async def running_tasks(session: AsyncSession) -> set[str]:
    """Return the keys, lowercased, of the tasks with a work run in progress (queued, running or waiting), no chat's."""
    query = select(func.lower(Run.task_key)).where(Run.status.in_(OPEN_RUN_STATUSES), Run.trigger != RunTrigger.PLAN)
    query = query.distinct()
    return set(await session.scalars(query))


async def active_by_pool(session: AsyncSession, pools: Collection[str]) -> dict[str, int]:
    """Count the active runs of each of `pools` (keyed): those whose slot is, or was last, one of its."""
    return await _by_pool(session, pools, Run.status.in_(OPEN_RUN_STATUSES))


async def held_by_pool(session: AsyncSession, pools: Collection[str]) -> dict[str, int]:
    """Count the runs holding a slot of each of `pools` (keyed): what its `max_concurrent_runs` counts."""
    return await _by_pool(session, pools, Run.holds_slot.is_(True))


async def _by_pool(session: AsyncSession, pools: Collection[str], counted: ColumnElement[bool]) -> dict[str, int]:
    query = select(Run.pool, func.count(Run.id)).where(counted, Run.pool.in_(sorted(pools))).group_by(Run.pool)
    return {str(pool): int(count) for pool, count in (await session.execute(query)).all()}


async def background_turn(session: AsyncSession, project: str) -> BackgroundTurn:
    """
    Read from the project's latest starts whether the next is kept for a background run.

    Only what `start_next` starts counts: never a person's start, a restart or a start that never reached Temporal.
    """
    runs = select(Run.trigger).join(Project, Project.id == Run.project_id).where(Project.name == project)
    started = runs.where(Run.trigger.in_((RunTrigger.SCHEDULER, *BACKGROUND)), counts_as_run())
    latest = await session.scalars(started.order_by(Run.created_at.desc(), Run.id.desc()).limit(KEPT_EVERY - 1))
    tasks = list(takewhile(lambda trigger: trigger not in BACKGROUND, latest))
    going = await session.scalar(runs.where(Run.trigger.in_(BACKGROUND), Run.status.in_(OPEN_RUN_STATUSES)).limit(1))
    return BackgroundTurn(tasks_since=len(tasks), going=going is not None)


async def slot_requests(
    session: AsyncSession, projects: list[str] | None = None, *, where: Sequence[ColumnElement[bool]] = ()
) -> list[SlotRequest]:
    """
    Return the runs asking for a slot (of `projects`, or every one), oldest first, with the harnesses each needs.

    `where` narrows them, by conditions on `Run`.
    """
    query = (
        select(
            Run.id,
            Project.name,
            Run.task_key,
            NotNullable(Run.wants_slot_at),
            Run.started_by,
            Run.created_at,
            Run.built_in,
            Run.kept_pool,
            Run.project_id,
            Run.worker_version,
            Run.workflow_type,
            Run.choice,
            Run.slot_harnesses,
        )
        .join(Project, Project.id == Run.project_id)
        .where(Run.wants_slot_at.is_not(None), Run.holds_slot.is_(False), Run.status != RunStatus.FINISHED, *where)
        .order_by(Run.wants_slot_at, Run.id)
    )
    if projects is not None:
        query = query.where(Project.name.in_(projects))
    rows = (await session.execute(query)).all()
    versions = {row.id: RunVersion(row.project_id, row.built_in, row.worker_version) for row in rows}
    needs = await needs_of(session, versions.values())
    return [
        SlotRequest(
            run_id=row.id,
            project=row.name,
            task_key=row.task_key,
            asked_at=row.wants_slot_at,
            by_person=row.started_by == StartedBy.PERSON,
            created_at=row.created_at,
            built_in=row.built_in,
            kept_pool=row.kept_pool,
            needs=with_session(
                known.of(row.choice) if (known := needs[versions[row.id]].get(row.workflow_type)) else (),
                kept_session(row.slot_harnesses),
            ),
        )
        for row in rows
    ]
