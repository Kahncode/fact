"""
A mirrored task as the Tasks page shows it, with its place in the queue (`docs/spec/ui-tasks.md`, Tasks).

The queue is the scheduler's own answer, never computed again here: `fact.api.scheduler_preview` (`queue` over the
mirror's first ready tasks) gives the start order and why each of them waits; a ready task past them has its holds
decided the same way (`fact.api.candidates.held_tasks`), and no position. A task is in one of these places:

- `running`: fact has a work run of it queued, running or waiting. A chat's run alone leaves the task in its own place.
- `next`: the scheduler would start it in this order (`position`, from 1, among the preview's), as soon as one of its
  project's runner pools has a slot (`hold` CAP) or a runner of its pool has a free slot (`hold` RUNNERS), or now
  (`hold` None).
- `held`: ready, but something holds it (`hold`: paused, needs a person, a dependency, its parent, the failure cap,
  incompatible, a factory problem; a paused, incompatible or factory-held project first, as the scheduler reads it, while
  `task_hold` and `task_hold_detail` name the task's own hold whatever holds its project), or the scheduler does not
  offer it at all (`hold` None, `hold_detail` says why: a parent without a work type).
- `not_ready`: not marked ready (`fact:planned`, or no `fact:ready`).

A closed task has no place. A held task may join the queue optimistically (`fact.api.optimistic_queue`).

A task's state is `fact.core.tasks.views.open_state` over the mirror's row, what blocks it as stored there
(`fact.api.mirror.compute.set_blocking`), so it is the state the list's SQL filters by (`fact.api.mirror.conditions`).
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum
from typing import Any

from fact.api.candidates import held_tasks
from fact.api.mirror.compute import Rows, has_label, is_human, is_marked_ready, is_ready, open_subs
from fact.api.mirror.issue import TRUSTED
from fact.api.mirror.reads import with_references
from fact.api.mirror.trust import distrust_of
from fact.api.optimistic_queue import Joined, optimistic_queue
from fact.api.run_now_rule import run_now_refusal
from fact.api.scheduler_preview import WAITING_TURN, preview
from fact.api.task_facts import ProjectFacts
from fact.api.tracker_links import task_url
from fact.core.holds import NEEDS_HUMAN
from fact.core.scheduler import Hold, PlannedTask, ReadyTask
from fact.core.settings import Settings
from fact.core.start_queue import hold_detail
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import is_issue, parse_key
from fact.core.tasks.github_fields import IDEA_LABEL, complexity, task_type
from fact.core.tasks.issue_trust import describe
from fact.core.tasks.views import open_state
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

_PARENT_WITHOUT_WORK = "a parent task without a work type does not run itself: the sub-issues do"
_NOT_OFFERED = "the scheduler does not offer it now: a run of it has not finished"
_UNDECIDED = "the scheduler does not offer it until fact has checked who wrote, edited and marked it ready"


@dataclass(frozen=True)
class Planned:
    """The scheduler's preview of a project's tasks, by lower-cased key, and the failure cap they count toward."""

    max_failed_runs: int
    tasks: dict[str, tuple[int | None, PlannedTask]] = field(default_factory=dict)
    joined: dict[str, Joined] = field(default_factory=dict)

    def in_order(self) -> list[str]:
        """Return the keys Next up lists first: those with a position, then those that join them."""
        return [key for key, (position, _) in self.tasks.items() if position is not None] + list(self.joined)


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
    waits_on_hidden: bool  # it also waits on a linked issue fact cannot see, which no key names
    gated_by: str | None  # its nearest ancestor not marked ready, part of `blocked_by`
    close_reason: str | None  # a closed task's: `completed`, `not_planned`, `duplicate`
    labels: list[str]
    type: str
    complexity: str
    priority: str
    depends_on: list[str]
    parent: str | None
    sub_issues: list[str]
    url: str | None
    place: QueuePlace | None  # None for a closed task
    closed_at: datetime | None = None  # when its tracker closed it (None for an internal task)
    optimistic_position: int | None = None  # its place when it joins Next up, `after` the tasks it waits on
    after: list[str] = Field(default_factory=list)
    run_now_refusal: str | None = None  # why a person may not start it now (`fact.api.run_now_rule`)


def _place(row: MirroredTask, *, running: bool, planned: Planned) -> QueuePlace:
    if running:
        return QueuePlace(queue=TaskQueue.running)
    found = planned.tasks.get(row.key.lower())
    if found is not None:
        position, entry = found
        own = entry.task.task_hold
        holds: dict[str, Any] = {"hold": entry.hold, "hold_detail": entry.detail, "task_hold": own}
        holds |= {"task_hold_detail": hold_detail(entry.task, own), "failed_runs": entry.task.failed_runs}
        holds["max_failed_runs"] = planned.max_failed_runs
        if entry.hold in WAITING_TURN:
            return QueuePlace(queue=TaskQueue.next, position=position, **holds)
        return QueuePlace(queue=TaskQueue.held, **holds)
    if not is_marked_ready(row):
        return QueuePlace(queue=TaskQueue.not_ready)
    own = Hold.NEEDS_HUMAN if has_label(row, NEEDS_HUMAN) else None  # said even while the scheduler does not offer it
    if not is_ready(row):  # an issue whose text is not trusted
        return QueuePlace(queue=TaskQueue.held, hold_detail=untrusted_detail(row), task_hold=own)
    parent = is_issue(row.key) and bool(row.sub_issues) and row.work_type is None
    why = _PARENT_WITHOUT_WORK if parent else _NOT_OFFERED
    return QueuePlace(queue=TaskQueue.held, hold_detail=why, task_hold=own)


def view_of(row: MirroredTask, rows: Rows, *, running: bool, planned: Planned) -> MirroredView:
    """Show the row as the Tasks page does, its state decided as the task source decides it."""
    labels = list(row.labels or [])
    blocked_by = [*([row.gated_by] if row.gated_by else []), *(row.waiting_on or [])]
    waits_on_open = bool(row.waiting_on) if row.waits_on_open is None else row.waits_on_open
    joined = planned.joined.get(row.key.lower())
    state = open_state(
        closed=row.state == "closed",
        needs_human=has_label(row, NEEDS_HUMAN),
        running=running,
        ready=is_marked_ready(row),
        blocked_by=blocked_by,
        idea=has_label(row, IDEA_LABEL),
        human_waits=is_human(row) and (row.gated_by is not None or waits_on_open),
        waits_on_hidden=row.waits_on_hidden,
    )
    return MirroredView(
        key=row.key,
        id=parse_key(row.key).id,
        title=row.title,
        state=state,
        blocked_by=blocked_by,
        waiting_on=list(row.waiting_on or []),
        waits_on_hidden=row.waits_on_hidden,
        gated_by=row.gated_by,
        close_reason=row.close_reason if row.state == "closed" else None,
        labels=labels,
        type=row.work_type or task_type(labels),
        complexity=row.complexity or complexity(labels),
        priority=row.priority,
        depends_on=row.depends_on,
        parent=row.parent,
        sub_issues=open_subs(row, rows),
        url=task_url(row.key),
        place=None if row.state == "closed" else _place(row, running=running, planned=planned),
        closed_at=row.closed_at if row.state == "closed" else None,
        optimistic_position=joined.position if joined else None,
        after=list(joined.after) if joined else [],
        run_now_refusal=run_now_refusal(
            row.key,
            labels,
            closed=row.state == "closed",
            running=running,
            gated_by=row.gated_by,
            waiting_on=row.waiting_on or [],
            waits_on_hidden=row.waits_on_hidden,
            distrust=distrust_of(row) if is_issue(row.key) and row.trust != TRUSTED else None,
        ),
    )


async def read_planned(
    settings: Settings, session: AsyncSession, facts: ProjectFacts, running: Collection[str]
) -> Planned:
    """Read the scheduler's preview of the project: its first ready tasks' places, and those that join them."""
    cap = settings.concurrency.max_failed_runs
    if facts.member is None:
        return Planned(cap)
    entries = (await preview(settings, session, [facts.member])).tasks
    found: dict[str, tuple[int | None, PlannedTask]] = {}
    position = 0
    for entry in entries:
        turn = entry.hold in WAITING_TURN
        position += turn
        found[entry.task.task_key.lower()] = (position if turn else None, entry)
    return Planned(cap, found, {j.task.task_key.lower(): j for j in optimistic_queue(entries, running)})


def _past(task: ReadyTask, facts: ProjectFacts) -> PlannedTask:
    """Say why a ready task past the preview's waits: its own hold or its project's, else only its turn."""
    if task.hold is not None:
        return PlannedTask(task=task, hold=task.hold, detail=hold_detail(task, task.hold))
    return PlannedTask(task=task, hold=facts.hold, detail=facts.pools_detail)


async def views_of(  # noqa: PLR0913 - what the project's preview and runs say
    settings: Settings,
    session: AsyncSession,
    rows: Sequence[MirroredTask],
    *,
    facts: ProjectFacts,
    running: Collection[str],
    planned: Planned | None = None,
) -> list[MirroredView]:
    """Show the project's `rows`; the preview is read when one of them needs it and `planned` does not give it."""
    active = {key.lower() for key in running}
    ready = [r for r in rows if is_ready(r) and r.key.lower() not in active]
    if planned is None:
        cap = settings.concurrency.max_failed_runs
        planned = await read_planned(settings, session, facts, active) if ready else Planned(cap)
    places = dict(planned.tasks)
    rest = [r for r in ready if r.key.lower() not in places]
    if rest and facts.member is not None:
        for task in await held_tasks(settings, session, facts.member, rest):
            places[task.task_key.lower()] = (None, _past(task, facts))
    planned = replace(planned, tasks=places)
    references = await with_references(session, rows)
    return [view_of(row, references, running=row.key.lower() in active, planned=planned) for row in rows]
