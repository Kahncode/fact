"""
One `task_held` notification for every task held with `fact:needs-human`, however it got the label.

fact's own holds (a run end, the failure cap, a forced stop) send theirs with the run that held the task. A task can
also carry the label without fact holding it: the planner creates issues with it, a person adds it by hand, the task
sync holds one it cannot read the parent or dependency of, or whose text is untrusted. Such a task gets one run-less
`task_held` (its `task_key` set, `run_id` None) when the mirror first sees it held (`fact.api.mirror.store.upsert`), and
the task sync's sweep (`notify_held_tasks`) adds it for any held row still without one. A task with an unresolved
`task_held` (its own or one of its runs'), or with a run in progress (whose end sends its own), or whose latest run a
person stopped, gets none. The usual release rules resolve it: the label removed or the issue closed
(`notification_resolve.task_released`), or a later run (`notification_resolve.run_created`).

Its body is the reason the card shows: an issue held for untrusted text says who made it untrusted and how a maintainer
releases it (`fact.core.tasks.issue_trust.describe`); any other says to do what the task asks.
"""

from datetime import datetime

from fact.api.mirror.trust import distrust_of
from fact.core.enums import DEFAULT_SEVERITY, NotificationType, RunOutcome, RunStatus
from fact.core.holds import NEEDS_HUMAN
from fact.core.models import Notification, Project, Run
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks.github_fields import READY_LABEL
from fact.core.tasks.issue_trust import describe
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

BODY = "Do what the task says, then choose Done."


def is_held(row: MirroredTask) -> bool:
    """Whether the task is open and carries `fact:needs-human`."""
    return row.state == "open" and any(n.lower() == NEEDS_HUMAN for n in row.labels or [])


def held_body(row: MirroredTask) -> str:
    """Say why the task is held and what releases it: its untrusted text, else what the task asks."""
    distrust = distrust_of(row) if row.trust_held_for else None
    if distrust is None:
        return BODY
    return (
        f"fact will not run it: {describe(distrust)}. A maintainer reads its title and body, then applies "
        f"`{READY_LABEL}` again or edits the text on GitHub, then chooses Done."
    )


def held_task_key(task_key: str, now: datetime) -> str:
    """Return the dedupe key of a run-less hold: one per time the task became held (a released one may be again)."""
    return f"task_held:{task_key}:{now.strftime('%Y%m%dT%H%M%S')}"


async def _covered(session: AsyncSession, task_key: str) -> bool:
    """Whether the task has an unresolved `task_held` (its own or a run's), or a run whose end will say."""
    runs = select(Run.id).where(func.lower(Run.task_key) == task_key.lower())
    open_hold = select(Notification.id).where(
        Notification.notification_type == NotificationType.TASK_HELD,
        Notification.resolved_at.is_(None),
        or_(func.lower(Notification.task_key) == task_key.lower(), Notification.run_id.in_(runs)),
    )
    if await session.scalar(open_hold.limit(1)) is not None:
        return True
    in_progress = select(Run.id).where(func.lower(Run.task_key) == task_key.lower(), Run.status != RunStatus.FINISHED)
    if await session.scalar(in_progress.limit(1)) is not None:
        return True
    # a person stopped its latest run: they know, so the hold sends nothing (a stopped run sends no `task_held`)
    latest = select(Run.outcome).where(func.lower(Run.task_key) == task_key.lower()).order_by(Run.created_at.desc())
    return await session.scalar(latest.limit(1)) == RunOutcome.STOPPED


async def notify_held(session: AsyncSession, row: MirroredTask, now: datetime) -> bool:
    """Add the run-less `task_held` of a held full row that has none; return whether one was added."""
    if row.minimal or row.project is None or not is_held(row) or await _covered(session, row.key):
        return False
    held_for = "is held: its text is not trusted" if row.trust_held_for and distrust_of(row) else "waits for you"
    title = f"{row.title or row.key} {held_for}"
    session.add(
        Notification(
            run_id=None,
            project_id=await session.scalar(select(Project.id).where(Project.name == row.project)),
            task_key=row.key,
            notification_type=NotificationType.TASK_HELD,
            severity=DEFAULT_SEVERITY[NotificationType.TASK_HELD],
            title=title[:300],
            body=held_body(row),
            dedupe_key=held_task_key(row.key, now)[:300],
        )
    )
    await session.flush()
    return True


async def notify_held_tasks(session: AsyncSession, now: datetime) -> list[str]:
    """Add the `task_held` of every held task in the mirror without one (the sweep); return their keys."""
    rows = await session.scalars(
        select(MirroredTask).where(
            MirroredTask.minimal.is_(False), MirroredTask.project.is_not(None), MirroredTask.state == "open"
        )
    )
    return [row.key for row in rows.all() if await notify_held(session, row, now)]
