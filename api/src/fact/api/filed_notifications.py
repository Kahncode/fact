"""
When a `task_filed` leaves the inbox: once its task no longer waits for triage (`docs/spec/notifications.md`).

A run files a task on its own (a `report`, a follow-up) and tells a person (`task_filed`, about the new task's key).
It only informs (`INFORMATIONAL_NOTIFICATION_TYPES`): reading it resolves it, and so does the task's triage, whoever
did it, should nobody read it:

- the task's mirror row turns `fact:ready`, or closed (`task_triaged`, from `fact.api.mirror_writes.save`);
- a run of the task is created, Plan's included (`fact.api.notification_resolve.run_created`);
- the task sync's sweep finds either from state alone (`resolve_triaged`, `fact.api.notification_sweep`).
"""

from fact.api.notification_resolve import resolve
from fact.core.enums import NotificationType
from fact.core.models import Notification, Run
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks.github_fields import READY_LABEL
from sqlalchemy import ColumnElement, NotNullable, func, select
from sqlalchemy.ext.asyncio import AsyncSession


def is_triaged(row: MirroredTask) -> bool:
    """Whether the mirror row says the task no longer waits for triage: closed, or `fact:ready` (a run is read apart)."""
    if row.state is None:  # never read
        return False
    return row.state != "open" or any(label.lower() == READY_LABEL for label in row.labels or [])


async def task_triaged(session: AsyncSession, task_key: str) -> int:
    """Resolve the `task_filed` about the task: it was triaged."""
    return await resolve(
        session,
        Notification.notification_type == NotificationType.TASK_FILED,
        func.lower(Notification.task_key) == task_key.lower(),
    )


async def resolve_triaged(session: AsyncSession, about: ColumnElement[bool]) -> int:
    """Resolve each `task_filed` among those `about` matches whose task has a run, or whose mirror row says it was triaged; return how many."""
    query = select(Notification.id, NotNullable(Notification.task_key)).where(
        Notification.notification_type == NotificationType.TASK_FILED,
        Notification.resolved_at.is_(None),
        Notification.task_key.is_not(None),
        about,
    )
    filed = [(id_, key.lower()) for id_, key in (await session.execute(query)).all()]
    if not filed:
        return 0
    keys = {key for _, key in filed}
    rows = await session.scalars(select(MirroredTask).where(func.lower(MirroredTask.key).in_(keys)))
    triaged = {row.key.lower() for row in rows if is_triaged(row)}
    ran = await session.scalars(select(func.lower(Run.task_key)).where(func.lower(Run.task_key).in_(keys)))
    triaged.update(ran)
    stale = [id_ for id_, key in filed if key in triaged]
    return await resolve(session, Notification.id.in_(stale)) if stale else 0
