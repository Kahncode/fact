"""
The Tasks page's list, read from the task mirror (`fact.api.mirror`), never from the tracker, with each task's place.

Its place in the queue (`docs/spec/ui-tasks.md`, Tasks).

The queue is the scheduler's own answer, never computed again here: `fact.api.scheduler_preview.preview` (`queue` over the
mirror's ready tasks) gives the start order and why each ready task waits. A task is in one of these places:

- `running`: fact has a run of it queued, running or waiting.
- `next`: the scheduler would start it in this order (`position`, from 1), as soon as one of its project's runner pools has a slot
  (`hold` CAP) or a runner of its pool has a free slot (`hold` RUNNERS), or now (`hold` None).
- `held`: ready, but something holds it (`hold`: paused, needs a person, a dependency, its parent, the failure cap,
  incompatible, a factory problem; a paused, incompatible or factory-held project first, as the scheduler reads it, while `task_hold` and
  `task_hold_detail` name the task's own hold whatever holds its project), or the scheduler does not offer it at all (`hold` None, `hold_detail` says why: a
  parent without a work type).
- `not_ready`: not marked ready (`fact:planned`, or no `fact:ready`).

A closed task, listed only when asked for (`project_tasks`), has no place.

A task's state is `fact.core.tasks.views.open_state` over the mirror's row, as the task source decides it over the
tracker. The mirror keeps every issue carrying a `fact:*` label and every internal task.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from fact.api.mirror.compute import (
    Rows,
    has_label,
    human_waits,
    is_marked_ready,
    is_ready,
    not_ready_ancestor,
)
from fact.api.mirror.reads import project_rows, with_references
from fact.api.mirror.trust import distrust_of
from fact.api.scheduler_preview import preview
from fact.api.tracker_links import task_url
from fact.core.holds import NEEDS_HUMAN
from fact.core.scheduler import Hold, PlannedTask
from fact.core.start_queue import hold_detail
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import is_issue, parse_key
from fact.core.tasks.github_fields import IDEA_LABEL, complexity, task_type
from fact.core.tasks.issue_trust import describe
from fact.core.tasks.views import open_state
from fact.core.types import PRIORITIES
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

# what only delays a task the scheduler would start: it stays in the queue, in its order
_WAITING_TURN = {None, Hold.CAP, Hold.RUNNERS}
_PARENT_WITHOUT_WORK = "a parent task without a work type does not run itself: its sub-issues do"
_NOT_OFFERED = "the scheduler does not offer it now: a run of it has not finished"
_UNDECIDED = "the scheduler does not offer it until fact has checked who wrote, edited and marked it ready"


def untrusted_detail(row: MirroredTask) -> str:
    """Say why an issue marked ready whose text is not trusted is not offered."""
    distrust = distrust_of(row)
    return f"the scheduler does not offer it: {describe(distrust)}" if distrust else _UNDECIDED


class TaskQueue(StrEnum):
    running = "running"
    next = "next"
    held = "held"
    not_ready = "not_ready"


class QueuePlace(BaseModel):
    """Where a task stands in the queue."""

    queue: TaskQueue
    position: int | None = None  # in `next`: its place in the start order, from 1
    hold: Hold | None = None  # what the scheduler reads first: a paused or incompatible project before the task's own
    hold_detail: str = ""
    task_hold: Hold | None = None  # the task's own hold, whatever holds its project: what to show for the task
    task_hold_detail: str = ""
    failed_runs: int = 0  # failed runs in a row, toward the failure cap (`concurrency.max_failed_runs`)
    max_failed_runs: int | None = None  # the failure cap


class MirroredView(BaseModel):
    """What the Tasks page shows of a mirrored task besides its runs."""

    key: str
    id: str
    title: str
    state: str
    blocked_by: list[str]
    waiting_on: list[str]  # its dependencies not done (the mirror's `waiting_on`), part of `blocked_by`
    gated_by: str | None  # its nearest ancestor not marked ready, part of `blocked_by`
    close_reason: str | None  # a closed task's: `completed`, `not_planned`, `duplicate`
    labels: list[str]
    type: str
    complexity: str
    priority: str
    effective_priority: str
    depends_on: list[str]
    parent: str | None
    sub_issues: list[str]
    url: str | None
    place: QueuePlace | None  # None for a closed task
    closed_at: datetime | None = None  # when its tracker closed it (None for an internal task)


def _open_subs(row: MirroredTask, rows: Rows) -> list[str]:
    return [k for k in row.sub_issues or [] if (sub := rows.get(k.lower())) is None or sub.state != "closed"]


def _place(row: MirroredTask, *, running: bool, planned: Planned) -> QueuePlace:
    if running:
        return QueuePlace(queue=TaskQueue.running)
    found = planned.tasks.get(row.key.lower())
    if found is not None:
        position, entry = found
        own = entry.task.task_hold
        holds = {"hold": entry.hold, "hold_detail": entry.detail, "task_hold": own}
        holds |= {"task_hold_detail": hold_detail(entry.task, own), "failed_runs": entry.task.failed_runs}
        holds["max_failed_runs"] = planned.max_failed_runs
        if entry.hold in _WAITING_TURN:
            return QueuePlace(queue=TaskQueue.next, position=position, **holds)
        return QueuePlace(queue=TaskQueue.held, **holds)
    if not is_marked_ready(row):
        return QueuePlace(queue=TaskQueue.not_ready)
    if not is_ready(row):  # an issue whose text is not trusted
        return QueuePlace(queue=TaskQueue.held, hold_detail=untrusted_detail(row))
    parent = is_issue(row.key) and bool(row.sub_issues) and row.work_type is None
    return QueuePlace(queue=TaskQueue.held, hold_detail=_PARENT_WITHOUT_WORK if parent else _NOT_OFFERED)


def view_of(row: MirroredTask, rows: Rows, *, running: bool, planned: Planned) -> MirroredView:
    """Show the row as the Tasks page does, its state decided as the task source decides it."""
    labels = list(row.labels or [])
    gated = not_ready_ancestor(row, rows) if is_issue(row.key) else None
    blocked_by = [*([gated] if gated else []), *(row.waiting_on or [])]
    state = open_state(
        closed=row.state == "closed",
        needs_human=has_label(row, NEEDS_HUMAN),
        running=running,
        ready=is_marked_ready(row),
        blocked_by=blocked_by,
        idea=has_label(row, IDEA_LABEL),
        human_waits=human_waits(row, rows),
    )
    return MirroredView(
        key=row.key,
        id=parse_key(row.key).id,
        title=row.title,
        state=state,
        blocked_by=blocked_by,
        waiting_on=list(row.waiting_on or []),
        gated_by=gated,
        close_reason=row.close_reason if row.state == "closed" else None,
        labels=labels,
        type=row.work_type or task_type(labels),
        complexity=row.complexity or complexity(labels),
        priority=row.priority,
        effective_priority=row.effective_priority,
        depends_on=list(row.depends_on or []),
        parent=row.parent,
        sub_issues=_open_subs(row, rows),
        url=task_url(row.key),
        place=None if row.state == "closed" else _place(row, running=running, planned=planned),
        closed_at=row.closed_at if row.state == "closed" else None,
    )


@dataclass(frozen=True)
class Planned:
    """The scheduler's preview of a project's tasks, by lower-cased key, and the failure cap they count toward."""

    tasks: dict[str, tuple[int | None, PlannedTask]]
    max_failed_runs: int


def _planned(tasks: list[PlannedTask], project: str) -> dict[str, tuple[int | None, PlannedTask]]:
    """Key the project's planned tasks by lower-cased key, each with its position among those waiting their turn."""
    found: dict[str, tuple[int | None, PlannedTask]] = {}
    position = 0
    for entry in (t for t in tasks if t.task.project == project):
        if entry.hold in _WAITING_TURN:
            position += 1
        found[entry.task.task_key.lower()] = (position if entry.hold in _WAITING_TURN else None, entry)
    return found


_QUEUE_ORDER = list(TaskQueue)


def _order(view: MirroredView) -> tuple[int, int, int, str]:
    """Order running, the queue in start order, held and not ready by effective priority, then closed; then key."""
    place = view.place
    priority = PRIORITIES.index(view.effective_priority) if view.effective_priority in PRIORITIES else len(PRIORITIES)
    if place is None:
        return len(_QUEUE_ORDER), 0, priority, view.key.lower()
    return _QUEUE_ORDER.index(place.queue), place.position or 0, priority, view.key.lower()


async def project_queue(
    state: State, session: AsyncSession, project: str, running: set[str], states: frozenset[str] = frozenset({"open"})
) -> list[MirroredView]:
    """Every task of the project in the mirror in `states`, with its place in the queue, in the page's order."""
    listed = await project_rows(session, project, states)
    rows = await with_references(session, listed)
    cap = state.settings.concurrency.max_failed_runs
    planned = Planned(_planned((await preview(state)).tasks, project), cap)
    active = {k.lower() for k in running}
    views = [view_of(row, rows, running=row.key.lower() in active, planned=planned) for row in listed]
    return sorted(views, key=_order)
