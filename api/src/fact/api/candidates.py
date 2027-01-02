"""
What `start_next` may start, read from the task mirror alone: no task source, no GitHub.

A project's tasks are its ready rows (an open issue labeled `fact:ready`, or a due internal task), each with why it
waits, if it does: PAUSED (its project is paused, `projects.paused`), BUDGET (it spent the daily budget,
`fact.api.budgets`), FACTORY (a factory problem refuses it: its `fact`
range only allows newer versions), INCOMPATIBLE (its
`fact` range excludes this version, from its `.fact/project.yaml` or the newest worker generation's
record), NEEDS_HUMAN (the label), PARENT (an
ancestor not ready), DEPENDENCY (the stored `waiting_on` and `waits_on_hidden`). A ready parent without a work type is not offered: the task sync closes it. Run history then drops a task
with a work run in progress and holds a failure-capped one
(`run_history_hold`), unless a person released it (`failure_cap.released`), and holds one a chat is open on
(CHAT_OPEN, `fact.api.open_chats`) when nothing else holds the task itself.

`candidates` is a project's first `CANDIDATES` tasks nothing holds, in start order (`fact.core.start_queue.start_order`: priority, a due
scheduled task first, then id), without those whose harnesses no pool that takes a run now has (`fact.api.version_needs`:
a task never routed may still be refused as it starts). It reads them a page
at a time (`fact.api.mirror.reads.candidate_rows`, which leaves out in SQL what holds a task by itself), a few pages at
most, so a pass costs the same however many tasks are ready. The preview (`ready_tasks`) reads its first `PREVIEWED`
ready tasks the same way, held ones included, and counts the others. The mirror may be stale: `start_next` re-reads each
before starting it.
"""

from collections import Counter
from collections.abc import Callable, Sequence

from fact.api.failure_cap import released
from fact.api.mirror.compute import Rows, has_label, is_ready, not_ready_ancestor
from fact.api.mirror.links import load_links
from fact.api.mirror.reads import candidate_rows, offered_counts, previewed_rows, with_ancestors
from fact.api.mirror.store import find
from fact.api.open_chats import chat_runs, uncommitted_chat
from fact.api.pool_loads import pool_loads
from fact.api.pools import Member, catalog, members
from fact.api.run_counts import active_by_project, run_histories, slot_requests
from fact.api.version_needs import task_needs
from fact.core.harness_needs import Needs
from fact.core.holds import NEEDS_HUMAN
from fact.core.logging import get_logger
from fact.core.pool_choice import pick
from fact.core.run_history import RunRecord, newest_counted, run_history_hold
from fact.core.scheduler import Hold, PoolLoad, ProjectLoad, ReadyTask, ReadyTasks
from fact.core.settings import Settings
from fact.core.start_queue import start_order
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import is_issue, parse_key
from sqlalchemy.ext.asyncio import AsyncSession

CANDIDATES = 10  # offered per project and `start_next`; each is re-read in turn until one starts

PAGE = 2 * CANDIDATES  # rows read at a time
MAX_PAGES = 10  # a project's rows read per `start_next` at most: the scheduler need not be perfect, it must scale

PREVIEWED = 50  # a project's first ready tasks the preview reads, held ones included

log = get_logger(__name__)


def _own_hold(row: MirroredTask, gated_by: str | None) -> Hold | None:
    """Return what holds the task itself, whatever holds its project."""
    if has_label(row, NEEDS_HUMAN):
        return Hold.NEEDS_HUMAN
    if gated_by is not None:
        return Hold.PARENT
    return Hold.DEPENDENCY if row.waiting_on or row.waits_on_hidden else None


def project_hold(member: Member) -> Hold | None:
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


def _task(row: MirroredTask, rows: Rows, member: Member, needs: Needs) -> ReadyTask:
    gated_by = not_ready_ancestor(row, rows) if is_issue(row.key) else None
    own = _own_hold(row, gated_by)
    return ReadyTask(
        project=member.project,
        task_key=row.key,
        task_id=parse_key(row.key).id,
        priority=row.priority,
        due=row.due_since is not None,
        waiting_on=list(row.waiting_on or []),
        waits_on_hidden=bool(row.waits_on_hidden),
        gated_by=gated_by,
        hold=project_hold(member) or own,
        task_hold=own,
        route_called_at=row.route_called_at,
        incompatible=member.incompatible,
        needs=needs,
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
    await load_links(session, ready)
    members = [(r, by_project[r.project]) for r in ready if r.project is not None]
    needs: dict[str, Needs] = {}
    for project in {member.project for _, member in members}:
        needs |= await task_needs(session, project, [r for r, member in members if member.project == project])
    tasks = [_task(r, rows, member, needs.get(r.key, ())) for r, member in members if _offered(r, member)]
    histories = await run_histories(session, keys={t.task_key for t in tasks})
    max_failed = settings.concurrency.max_failed_runs
    kept = (apply_history(t, histories.get((t.project, t.task_key), []), max_failed) for t in tasks)
    found = await released(session, [t for t in kept if t is not None])
    return await _with_chats(session, found, histories)


async def _with_chats(
    session: AsyncSession, tasks: list[ReadyTask], histories: dict[tuple[str, str], list[RunRecord]]
) -> list[ReadyTask]:
    """Hold CHAT_OPEN each task an unsettled chat is open on, when nothing holds the task itself."""
    keys = [(t.project, t.task_key) for t in tasks]
    newest = {key: run_id for key in keys if (run_id := uncommitted_chat(histories.get(key, []))) is not None}
    chats = await chat_runs(session, newest.values())
    held = {key for key, run_id in newest.items() if run_id in chats}
    return [_chat_held(t) if (t.project, t.task_key) in held and t.task_hold is None else t for t in tasks]


def _chat_held(task: ReadyTask) -> ReadyTask:
    return task.model_copy(update={"hold": task.hold or Hold.CHAT_OPEN, "task_hold": Hold.CHAT_OPEN})


async def held_tasks(
    settings: Settings, session: AsyncSession, member: Member, rows: list[MirroredTask]
) -> list[ReadyTask]:
    """Return those of the project's `rows` the scheduler offers, in start order, each with its hold."""
    return sorted(await _with_holds(settings, session, rows, {member.project: member}), key=start_order)


def _taken(task: ReadyTask, pools: Sequence[PoolLoad]) -> bool:
    """Whether one of `pools` takes the task now, as far as the harnesses it needs are known."""
    return not task.needs or not pools or pick(pools, needs=task.needs).pool is not None


async def candidates(
    settings: Settings, session: AsyncSession, member: Member, pools: Sequence[PoolLoad] = ()
) -> list[ReadyTask]:
    """
    Return the project's first `CANDIDATES` tasks nothing holds, read a page at a time in start order (`candidate_rows`).

    It stops after `MAX_PAGES`: a project whose first pages hold only tasks held in ways SQL does not see (a parent
    not ready, the failure cap, no pool of `pools` with its harnesses that takes it) offers none this time, rather than a pass reading every ready task.
    """
    return await waiting_tasks(settings, session, member, lambda task: _taken(task, pools))


async def waiting_tasks(
    settings: Settings, session: AsyncSession, member: Member, wanted: Callable[[ReadyTask], bool]
) -> list[ReadyTask]:
    """Return the project's first `CANDIDATES` tasks nothing else holds that are `wanted`, within the same limits."""
    found: list[ReadyTask] = []
    if project_hold(member) is not None:  # a held project's tasks are all held
        return found
    for page in range(MAX_PAGES):
        rows = await candidate_rows(session, member.project, offset=page * PAGE, limit=PAGE)
        tasks = await _with_holds(settings, session, rows, {member.project: member})
        found += [t for t in tasks if t.hold is None and wanted(t)]
        if len(found) >= CANDIDATES or len(rows) < PAGE:
            return sorted(found, key=start_order)[:CANDIDATES]
    log.warning("candidates_scan_capped", project=member.project, rows=MAX_PAGES * PAGE, found=len(found))
    return sorted(found, key=start_order)[:CANDIDATES]


async def due_waiting(settings: Settings, session: AsyncSession, member: Member) -> frozenset[str]:
    """Return the keys of the project's due scheduled tasks nothing holds, whatever their priority (a page at most)."""
    due = MirroredTask.due_since.is_not(None)
    rows = await candidate_rows(session, member.project, due, offset=0, limit=PAGE)
    tasks = await _with_holds(settings, session, rows, {member.project: member})
    return frozenset(t.task_key for t in tasks if t.hold is None)


async def still_ready(settings: Settings, session: AsyncSession, member: Member, key: str) -> bool:
    """Whether task `key` is still one nothing holds, by the mirror as it is now (after a re-read)."""
    row = await find(session, key)
    return row is not None and any(t.hold is None for t in await held_tasks(settings, session, member, [row]))


async def ready_tasks(settings: Settings, session: AsyncSession, found: list[Member] | None = None) -> ReadyTasks:
    """
    Return each project's first `PREVIEWED` ready tasks in start order, with their holds, and how many more it has.

    With them each pool's load and the runs asking for a slot; of `found` alone when given, else of every project.
    """
    found = await members(settings, session) if found is None else found
    active, by_project = await active_by_project(session), {m.project: m for m in found}
    rows = [row for m in found for row in await previewed_rows(session, m.project, limit=PREVIEWED)]
    tasks = sorted(await _with_holds(settings, session, rows, by_project), key=lambda t: (t.project, start_order(t)))
    read = Counter(row.project for row in rows)
    full = [name for name, count in read.items() if name is not None and count == PREVIEWED]
    ready = await offered_counts(session, full) if full else {}
    more = {name: count - PREVIEWED for name, count in ready.items()}
    pools = await pool_loads(session, catalog(found))
    projects = [
        ProjectLoad(project=m.project, active=active.get(m.project, 0), more_ready=more.get(m.project, 0))
        for m in found
    ]
    requests = await slot_requests(session, [m.project for m in found])
    return ReadyTasks(tasks=tasks, projects=projects, pools=pools, requests=requests)
