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
(`run_history_hold`), unless a person released it (`failure_cap.released`), and holds one a chat is open on
(CHAT_OPEN, `fact.api.open_chats`) when nothing else holds the task itself.

`candidates` is, for each project of the pool, the one with the fewest active runs first, its first `CANDIDATES` tasks
nothing holds, in start order (`fact.core.scheduler.start_order`: effective priority, then id). It reads them a page
at a time (`fact.api.mirror.reads.candidate_rows`, which leaves out in SQL what holds a task by itself), a few pages at
most, so a pass costs the same however many tasks are ready. The mirror may be stale: `start_next` re-reads each
before starting it.
"""

from datetime import UTC, datetime

from fact.api.capacity import connected
from fact.api.failure_cap import released
from fact.api.mirror.compute import Rows, has_label, is_ready, not_ready_ancestor
from fact.api.mirror.reads import candidate_rows, ready_rows, with_ancestors
from fact.api.open_chats import chat_runs, may_hold_chat
from fact.api.pool_pauses import effective_pauses
from fact.api.pools import Member, catalog, loads, members
from fact.api.run_counts import active_by_project, held_by_project, run_histories, slot_requests
from fact.core.holds import NEEDS_HUMAN
from fact.core.logging import get_logger
from fact.core.run_history import RunRecord, newest_counted, run_history_hold
from fact.core.scheduler import Hold, ReadyTask, ReadyTasks, start_order
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import is_issue, parse_key
from sqlalchemy.ext.asyncio import AsyncSession

CANDIDATES = 10  # offered per project and `start_next`; each is re-read in turn until one starts

PAGE = 2 * CANDIDATES  # rows read at a time
MAX_PAGES = 10  # a project's rows read per `start_next` at most: the scheduler need not be perfect, it must scale

Ready = dict[str, list[ReadyTask]]  # by project

log = get_logger(__name__)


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
    last = newest_counted(history)
    update = {
        "failed_runs": failed,
        "last_run_id": last.run_id if last else None,
        "hold": task.hold or hold,
        "task_hold": task.task_hold or hold,
    }
    return task.model_copy(update=update)


async def _with_holds(
    settings: Settings, session: AsyncSession, ready: list[MirroredTask], by_project: dict[str, Member]
) -> list[ReadyTask]:
    """Return the rows the scheduler offers, each with its hold; their ancestors and runs are read for them alone."""
    rows = await with_ancestors(session, ready)
    tasks = [_task(r, rows, by_project[r.project]) for r in ready if _offered(r, by_project[r.project])]
    histories = await run_histories(session, keys={t.task_key for t in tasks})
    max_failed = settings.concurrency.max_failed_runs
    kept = (apply_history(t, histories.get((t.project, t.task_key), []), max_failed) for t in tasks)
    found = await released(session, [t for t in kept if t is not None])
    return await _with_chats(session, found, histories)


async def _with_chats(
    session: AsyncSession, tasks: list[ReadyTask], histories: dict[tuple[str, str], list[RunRecord]]
) -> list[ReadyTask]:
    """Hold CHAT_OPEN each task an unsettled chat is open on, when nothing holds the task itself."""
    newest = {(t.project, t.task_key): h[0] for t in tasks if (h := histories.get((t.project, t.task_key)))}
    chats = await chat_runs(session, [r.run_id for r in newest.values() if may_hold_chat(r)])
    held = {key for key, record in newest.items() if record.run_id in chats}
    return [_chat_held(t) if (t.project, t.task_key) in held and t.task_hold is None else t for t in tasks]


def _chat_held(task: ReadyTask) -> ReadyTask:
    return task.model_copy(update={"hold": task.hold or Hold.CHAT_OPEN, "task_hold": Hold.CHAT_OPEN})


async def _ready(settings: Settings, session: AsyncSession, found: list[Member], key: str | None = None) -> Ready:
    """Each member's ready tasks (only task `key` when given) in start order, each with its hold; none a history drops."""
    by_project = {m.project: m for m in found}
    tasks = await _with_holds(settings, session, await ready_rows(session, by_project, key=key), by_project)
    grouped: Ready = {m.project: [] for m in found}
    for task in sorted(tasks, key=start_order):
        grouped[task.project].append(task)
    return grouped


async def _project_candidates(settings: Settings, session: AsyncSession, member: Member) -> list[ReadyTask]:
    """
    Return the project's first `CANDIDATES` tasks nothing holds, read a page at a time in start order (`candidate_rows`).

    It stops after `MAX_PAGES`: a project whose first pages hold only tasks held in ways SQL does not see (a parent
    not ready, the failure cap) offers none this time, rather than a pass reading every ready task.
    """
    found: list[ReadyTask] = []
    for page in range(MAX_PAGES):
        rows = await candidate_rows(session, member.project, offset=page * PAGE, limit=PAGE)
        tasks = await _with_holds(settings, session, rows, {member.project: member})
        found += [t for t in tasks if t.hold is None]
        if len(found) >= CANDIDATES or len(rows) < PAGE:
            return sorted(found, key=start_order)[:CANDIDATES]
    log.warning("candidates_scan_capped", project=member.project, rows=MAX_PAGES * PAGE, found=len(found))
    return sorted(found, key=start_order)[:CANDIDATES]


async def candidates(
    settings: Settings, session: AsyncSession, pool: list[Member], active: dict[str, int]
) -> list[ReadyTask]:
    """Each project's first `CANDIDATES` tasks nothing holds, in start order, the project with fewest active runs first."""
    found: list[ReadyTask] = []
    for member in sorted(pool, key=lambda m: (active.get(m.project, 0), m.project)):
        if _project_hold(member) is None:  # a held project's tasks are all held
            found += await _project_candidates(settings, session, member)
    return found


async def still_ready(settings: Settings, session: AsyncSession, member: Member, key: str) -> bool:
    """Whether task `key` is still one nothing holds, by the mirror as it is now (after a re-read)."""
    ready = await _ready(settings, session, [member], key)
    return any(t.task_key.lower() == key.lower() and t.hold is None for t in ready[member.project])


async def ready_tasks(settings: Settings, session: AsyncSession) -> ReadyTasks:
    """Every project's ready tasks with their holds, each pool's slots held against its cap, the runs asking for one."""
    active, found = await active_by_project(session), await members(settings, session)
    ready = await _ready(settings, session, found)
    tasks = [t for member in found for t in ready[member.project]]
    runners = await connected(session, datetime.now(UTC))
    pauses = await effective_pauses(catalog(settings, found), session)
    pools, projects = loads(settings, found, active, await held_by_project(session), runners, pauses=pauses)
    requests = await slot_requests(session, [m.project for m in found])
    return ReadyTasks(tasks=tasks, projects=projects, pools=pools, requests=requests)
