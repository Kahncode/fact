"""
What `start_next` may start, read from the task mirror alone: no task source, no GitHub.

A project's tasks are its ready rows (an open issue labeled `fact:ready`, or a due internal task), each with why it
waits, if it does: PAUSED (its project is paused, `projects.paused`), BUDGET (it spent its daily budget,
`fact.api.budgets`), FACTORY (a factory problem refuses it: its `fact`
range only allows newer versions), INCOMPATIBLE (its
`fact` range excludes this version, from its `.fact/project.yaml` (checkout or home) or the newest worker generation's
record), NEEDS_HUMAN (the label), PARENT (an
ancestor not ready), DEPENDENCY (the stored `waiting_on`). A ready parent without a work type is not offered: the task sync closes it. Run history then drops a task
with a run in progress and holds a failure-capped one
(`run_history_hold`), unless a person released it (`failure_cap.released`).

`candidates` is, for each project of the pool, the one with the fewest active runs first, its first `CANDIDATES` tasks
nothing holds, in start order (`fact.core.scheduler.start_order`: effective priority, then id). The mirror may be
stale: `start_next` re-reads each before starting it.
"""

from datetime import UTC, datetime

from fact.api.capacity import connected
from fact.api.failure_cap import released
from fact.api.mirror.compute import Rows, has_label, is_ready, load, not_ready_ancestor
from fact.api.pool_pauses import effective_pauses
from fact.api.pools import Member, catalog, loads, members
from fact.api.run_counts import active_by_project, held_by_project, run_histories, slot_requests
from fact.core.holds import NEEDS_HUMAN
from fact.core.scheduler import Hold, ReadyTask, ReadyTasks, RunRecord, run_history_hold, start_order
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import is_issue, parse_key
from sqlalchemy.ext.asyncio import AsyncSession

CANDIDATES = 10  # read from the mirror per project and `start_next`; each is re-read in turn until one starts


def _own_hold(row: MirroredTask, gated_by: str | None) -> Hold | None:
    """Return what holds the task itself, whatever holds its project."""
    if has_label(row, NEEDS_HUMAN):
        return Hold.NEEDS_HUMAN
    if gated_by is not None:
        return Hold.PARENT
    return Hold.DEPENDENCY if row.waiting_on else None


def _project_hold(member: Member) -> Hold | None:
    if member.paused:
        return Hold.PAUSED
    if member.over_budget:
        return Hold.BUDGET
    if not member.incompatible:
        return None
    return Hold.FACTORY if member.factory_problem else Hold.INCOMPATIBLE


def _offered(row: MirroredTask, member: Member) -> bool:
    parent_without_work = is_issue(row.key) and bool(row.sub_issues) and row.work_type is None
    return row.project == member.project and is_ready(row) and not parent_without_work


def _task(row: MirroredTask, rows: Rows, member: Member) -> ReadyTask:
    gated_by = not_ready_ancestor(row, rows) if is_issue(row.key) else None
    own = _own_hold(row, gated_by)
    return ReadyTask(
        project=member.project,
        task_key=row.key,
        task_id=parse_key(row.key).id,
        priority=row.priority,  # type: ignore[arg-type]
        effective_priority=row.effective_priority,  # type: ignore[arg-type]
        waiting_on=list(row.waiting_on or []),
        gated_by=gated_by,
        hold=_project_hold(member) or own,
        task_hold=own,
        incompatible=member.incompatible,
    )


def apply_history(task: ReadyTask, history: list[RunRecord], max_failed: int) -> ReadyTask | None:
    """Return the task as the scheduler sees it after its runs; None when it is not offered."""
    offered, failed, hold = run_history_hold(history, max_failed)
    if not offered:
        return None
    last = history[0].run_id if history else None
    update = {
        "failed_runs": failed,
        "last_run_id": last,
        "hold": task.hold or hold,
        "task_hold": task.task_hold or hold,
    }
    return task.model_copy(update=update)


async def pool_tasks(settings: Settings, session: AsyncSession, member: Member) -> list[ReadyTask]:
    """Every ready task of the project in the mirror, in start order, each with its hold; none a run history drops."""
    rows = await load(session)
    tasks = [_task(r, rows, member) for r in rows.values() if _offered(r, member)]
    histories = await run_histories(session)
    max_failed = settings.concurrency.max_failed_runs
    kept = (apply_history(t, histories.get((t.project, t.task_key), []), max_failed) for t in tasks)
    return sorted(await released(session, [t for t in kept if t is not None]), key=start_order)


async def candidates(
    settings: Settings, session: AsyncSession, pool: list[Member], active: dict[str, int]
) -> list[ReadyTask]:
    """Each project's first `CANDIDATES` tasks nothing holds, in start order, the project with fewest active runs first."""
    found: list[ReadyTask] = []
    for member in sorted(pool, key=lambda m: (active.get(m.project, 0), m.project)):
        found += [t for t in await pool_tasks(settings, session, member) if t.hold is None][:CANDIDATES]
    return found


async def still_ready(settings: Settings, session: AsyncSession, member: Member, key: str) -> bool:
    """Whether task `key` is still one nothing holds, by the mirror as it is now (after a re-read)."""
    return any(
        t.task_key.lower() == key.lower() and t.hold is None for t in await pool_tasks(settings, session, member)
    )


async def ready_tasks(settings: Settings, session: AsyncSession) -> ReadyTasks:
    """Every project's ready tasks with their holds, each pool's slots held against its cap, the runs asking for one."""
    active, found = await active_by_project(session), await members(settings, session)
    tasks = [t for member in found for t in await pool_tasks(settings, session, member)]
    runners = await connected(session, datetime.now(UTC))
    pauses = await effective_pauses(catalog(settings, found), session)
    pools, projects = loads(settings, found, active, await held_by_project(session), runners, pauses=pauses)
    requests = await slot_requests(session, [m.project for m in found])
    return ReadyTasks(tasks=tasks, projects=projects, pools=pools, requests=requests)
