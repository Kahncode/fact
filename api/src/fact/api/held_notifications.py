"""
One `task_held` notification for every task held with `fact:needs-human`, however it got the label.

fact's own holds (a run end, the failure cap, a forced stop) send theirs with the run that held the task. A task can
also carry the label without fact holding it: the planner creates issues with it, a person adds it by hand, the task
sync holds one it cannot read the parent or dependency of, or whose text is untrusted. Such a task gets one run-less
`task_held` (its `task_key` set, `run_id` None) when the mirror first sees it held (`fact.api.mirror_writes.save`), and
the task sync's sweep (`notify_held_tasks`) adds it for any held row still without one. A task with an unresolved
`task_held` (its own or one of its runs'), or the open question of a run that failed (`fact.api.failed_questions`), or with a run in progress (whose end sends its own; a chat's planning run
does not count, as a chat never releases a hold), or whose latest run a person stopped, gets none. The usual release rules resolve it: the label removed or the issue closed
(`notification_resolve.task_released`), or a later run (`notification_resolve.run_created`).

A human task (`type:human`, `docs/spec/planning.md`, Human tasks) gets its own only once it is due: everything it
depends on done and every ancestor ready. `notify_held` sends it only when given `due` (`fact.api.human_tasks`, which
judges it over the mirror's rows after a hydrate and in the sweep), so neither the save that first sees it nor the
sweep here sends it early.

Its body is the reason the card shows: an issue held for untrusted text says who made it untrusted and how a maintainer
releases it (`fact.core.tasks.issue_trust.describe`); any other says to do what the task asks.
"""

from dataclasses import dataclass
from datetime import datetime

from fact.api.failed_questions import of_failed_run
from fact.api.mirror.compute import labels_name
from fact.api.mirror.trust import distrust_of
from fact.core.enums import DEFAULT_SEVERITY, NotificationType, RunOutcome, RunStatus, RunTrigger
from fact.core.holds import NEEDS_HUMAN, held_title
from fact.core.models import Notification, Project, Run
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks.github_fields import READY_LABEL, is_human_task
from fact.core.tasks.issue_trust import describe
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

BODY = "Do what the task says, then choose Done."


@dataclass(frozen=True)
class Due:
    """A human task found due; `unfinished` names its dependencies closed without completing, which its body says."""

    unfinished: tuple[str, ...] = ()


def is_held(row: MirroredTask) -> bool:
    """Whether the task is open and carries `fact:needs-human`."""
    return row.state == "open" and any(n.lower() == NEEDS_HUMAN for n in row.labels or [])


def held_body(row: MirroredTask, due: Due | None = None) -> str:
    """Say why the task is held and what releases it: its untrusted text, else what the task asks."""
    distrust = distrust_of(row) if row.trust_held_for else None
    if distrust is None and due is not None and due.unfinished:
        closed = ", ".join(due.unfinished)
        return (
            f"{closed} closed without being done: decide whether this task still makes sense, then do it and choose "
            "Done, or choose Drop."
        )
    if distrust is None:
        return BODY
    return (
        f"fact will not run this task: {describe(distrust)}. A maintainer reads its title and body, then applies "
        f"`{READY_LABEL}` again or edits the text on GitHub, then chooses Done."
    )


def held_task_key(task_key: str, now: datetime) -> str:
    """Return the dedupe key of a run-less hold: one per time the task became held (a released one may be again)."""
    return f"task_held:{task_key}:{now.strftime('%Y%m%dT%H%M%S')}"


async def _covered(session: AsyncSession, task_key: str) -> bool:
    """Whether the task has an unresolved `task_held` or question of a failed run, or a run whose end will say."""
    runs = select(Run.id).where(func.lower(Run.task_key) == task_key.lower())
    open_hold = select(Notification.id).where(
        or_(Notification.notification_type == NotificationType.TASK_HELD, of_failed_run()),
        Notification.resolved_at.is_(None),
        or_(func.lower(Notification.task_key) == task_key.lower(), Notification.run_id.in_(runs)),
    )
    if await session.scalar(open_hold.limit(1)) is not None:
        return True
    in_progress = select(Run.id).where(
        func.lower(Run.task_key) == task_key.lower(),
        Run.status != RunStatus.FINISHED,
        Run.trigger != RunTrigger.PLAN,  # a chat's run sends no hold at its end: the hold shows beside it
    )
    if await session.scalar(in_progress.limit(1)) is not None:
        return True
    # a person stopped its latest run (a chat's aside): they know, so the hold sends nothing (a stopped run sends no `task_held`)
    latest = select(Run.outcome).where(func.lower(Run.task_key) == task_key.lower(), Run.trigger != RunTrigger.PLAN)
    latest = latest.order_by(Run.created_at.desc())
    return await session.scalar(latest.limit(1)) == RunOutcome.STOPPED


async def notify_held(session: AsyncSession, row: MirroredTask, now: datetime, due: Due | None = None) -> bool:
    """
    Add the run-less `task_held` of a held full row that has none; return whether one was added.

    A human task gets one only with `due`, once it is due (`fact.api.human_tasks`).
    """
    if row.minimal or row.project is None or not is_held(row):
        return False
    if (is_human_task(row.labels or []) and due is None) or await _covered(session, row.key):
        return False
    name = row.title or row.key
    reason = "its text is not trusted" if row.trust_held_for and distrust_of(row) else None
    title = held_title(name, reason) if reason else f"{name} waits for you"
    session.add(
        Notification(
            run_id=None,
            project_id=await session.scalar(select(Project.id).where(Project.name == row.project)),
            task_key=row.key,
            notification_type=NotificationType.TASK_HELD,
            severity=DEFAULT_SEVERITY[NotificationType.TASK_HELD],
            title=title[:300],
            body=held_body(row, due),
            held_reason=reason,
            dedupe_key=held_task_key(row.key, now)[:300],
        )
    )
    await session.flush()
    return True


async def held_rows(session: AsyncSession, project: str) -> list[MirroredTask]:
    """Read the project's open full rows that may carry `fact:needs-human`."""
    query = select(MirroredTask).where(
        MirroredTask.minimal.is_(False),
        MirroredTask.project == project,
        MirroredTask.state == "open",
        labels_name(NEEDS_HUMAN),
    )
    return list(await session.scalars(query))  # a superset of `is_held`


async def notify_held_tasks(session: AsyncSession, now: datetime, project: str) -> list[str]:
    """Add the `task_held` of every held task of the project without one; return their keys."""
    return [row.key for row in await held_rows(session, project) if await notify_held(session, row, now)]
