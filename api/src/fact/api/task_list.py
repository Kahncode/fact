"""
A page of a project's tasks and the counts of its lists, filtered, ordered, counted and paged in SQL (`TaskFilter`).

Only the page's rows are read, with what they name: their sub-issues, their runs, totals and schedules, and the states
of the tasks they wait on. A page with a ready task also reads the scheduler's preview, a bounded number of rows, which
places it in the queue (`fact.api.task_queue`). So a list costs the same however many tasks the project has.
"""

from collections.abc import Collection, Mapping, Sequence

from fact.api.projects import registered_ref
from fact.api.run_counts import running_tasks
from fact.api.task_facts import ProjectFacts, project_facts
from fact.api.task_filter import QueueGroup, TaskFilter
from fact.api.task_groups import queue_group
from fact.api.task_last_runs import last_runs
from fact.api.task_list_sql import closed_condition, listed, open_condition, ordered
from fact.api.task_queue import Planned, read_planned, views_of
from fact.api.task_relations import related
from fact.api.task_schedules import schedules_of
from fact.api.task_schemas import QueueGroupCount, QueueSummary, TaskOut, TaskPage
from fact.api.task_totals import TaskTotals, task_totals
from fact.core.pool_pause import RunPause
from fact.core.scheduler import Hold
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask
from sqlalchemy import String, case, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State


async def _with_runs(
    session: AsyncSession, project: str, tasks: list[TaskOut], pauses: Mapping[str, RunPause]
) -> list[TaskOut]:
    keys = [task.key for task in tasks]
    last, work = await last_runs(session, project, keys, pauses)
    totals = await task_totals(session, project, keys)
    return [
        task.model_copy(
            update={
                "last_run": last.get(task.key.lower()),
                "last_work_run": work.get(task.key.lower()),
                "totals": totals.get(task.key.lower(), TaskTotals()),
            }
        )
        for task in tasks
    ]


async def _scheduled(
    state: State, session: AsyncSession, project: str, rows: Sequence[MirroredTask], tasks: list[TaskOut]
) -> list[TaskOut]:
    """Add each scheduled task's schedule, its next fire read from Temporal."""
    ref = await registered_ref(session, project)
    if ref is None or not any(row.cron is not None for row in rows):
        return tasks
    await session.commit()  # no transaction stays open while Temporal answers
    schedules = await schedules_of(state.temporal, ref.home, project, rows)
    return [task.model_copy(update={"schedule": schedules.get(task.key.lower())}) for task in tasks]


async def task_page(state: State, session: AsyncSession, project: str, filters: TaskFilter) -> TaskPage:
    """Return the page of the project's tasks `filters` asks for, and how many match."""
    settings: Settings = state.settings
    facts, active = await project_facts(settings, session, project), await running_tasks(session)
    planned = await read_planned(settings, session, facts, active) if filters.queue_group is not None else Planned(0)
    matching = listed(project, filters, facts, planned.joined)
    is_open, is_closed = open_condition(), closed_condition(filters)
    counts = select(func.sum(case((is_open, 1), else_=0)), func.sum(case((is_closed, 1), else_=0))).where(*matching)
    opened, closed = (int(count or 0) for count in (await session.execute(counts)).one())
    scope = {"open": is_open, "closed": is_closed, "all": is_open | is_closed}[filters.scope]
    order = ordered(filters.order, facts, planned.in_order() if filters.queue_group == QueueGroup.next else [])
    query = select(MirroredTask).where(*matching, scope).order_by(*order)
    rows = list(await session.scalars(query.offset(filters.offset).limit(filters.limit)))
    views = await views_of(
        settings, session, rows, facts=facts, running=active, planned=planned if filters.queue_group else None
    )
    blocking = [view.key for view in views if view.state == "planned"]  # the one state whose row says what waits on it
    tasks = await related(session, project, views, facts, blocking=blocking)
    tasks = await _scheduled(state, session, project, rows, await _with_runs(session, project, tasks, facts.pauses))
    total = {"open": opened, "closed": closed, "all": opened + closed}[filters.scope]
    return TaskPage(tasks=tasks, total=total, open=opened, closed=closed)


async def one_task(settings: Settings, session: AsyncSession, project: str, row: MirroredTask) -> TaskOut:
    """Return the project's task of `row` with its place in the queue and its relations, without its runs."""
    facts, active = await project_facts(settings, session, project), await running_tasks(session)
    views = await views_of(settings, session, [row], facts=facts, running=active)
    return (await related(session, project, views, facts, blocking=[row.key]))[0]


def _optimistic(facts: ProjectFacts, joined: Collection[str], next_up: int) -> int:
    """Count the tasks of Next up the scheduler would not start now: those that join it, or all while paused."""
    return next_up if facts.hold == Hold.PAUSED else len(joined)


async def queue_summary(state: State, session: AsyncSession, project: str) -> QueueSummary:
    """Count each group of the project's queue."""
    settings: Settings = state.settings
    facts, active = await project_facts(settings, session, project), await running_tasks(session)
    planned = await read_planned(settings, session, facts, active)
    group = queue_group(facts, planned.joined).label("queue_group")
    rows = select(group).where(*listed(project, TaskFilter(), facts), open_condition()).subquery()
    query = select(rows.c.queue_group, func.count()).group_by(rows.c.queue_group)
    counts = {name: int(count) for name, count in await session.execute(query)}
    optimistic = _optimistic(facts, planned.joined, counts.get(QueueGroup.next, 0))
    counts[QueueGroup.next] = counts.get(QueueGroup.next, 0) - optimistic
    return QueueSummary(
        groups=[QueueGroupCount(group=g, count=counts[g]) for g in QueueGroup if counts.get(g)],
        optimistic=optimistic,
        hold=facts.hold,
        open_tasks=sum(counts.values()) + optimistic,
    )


async def project_labels(session: AsyncSession, project: str) -> list[str]:
    """Return every label the project's tasks carry, sorted: each set of labels is read once."""
    query = select(cast(MirroredTask.labels, String).label("text"), func.min(MirroredTask.id).label("id"))
    query = query.where(MirroredTask.project == project, MirroredTask.minimal.is_(False))
    sets = query.group_by(cast(MirroredTask.labels, String)).subquery()
    found = await session.scalars(select(MirroredTask.labels).join(sets, sets.c.id == MirroredTask.id))
    return sorted({label for labels in found for label in labels or []})
