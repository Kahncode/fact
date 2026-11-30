"""
What a task needs from a person, as far as fact knows, for the task's page.

The newest unresolved notification of the task (its own, such as the hold of a task fact did not hold, or one of its
runs') that asks for one: a gate waiting with its question, a hold, a failed run.
"""

from fact.api.task_schemas import TaskNeeds
from fact.core.enums import NotificationKind
from fact.core.models import Notification
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

ASKING = (NotificationKind.GATE_WAITING, NotificationKind.TASK_HELD, NotificationKind.RUN_FAILED)


async def task_needs(session: AsyncSession, task_key: str, run_ids: list[str]) -> TaskNeeds | None:
    """Return the newest unresolved asking notification of the task or these runs of it; None when none is open."""
    query = (
        select(Notification)
        .where(
            or_(func.lower(Notification.task_key) == task_key.lower(), Notification.run_id.in_(run_ids)),
            Notification.resolved_at.is_(None),
            Notification.kind.in_([str(kind) for kind in ASKING]),
        )
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(1)
    )
    found = await session.scalar(query)
    if found is None:
        return None
    return TaskNeeds(notification_id=found.id, run_id=found.run_id, kind=found.kind, title=found.title, body=found.body)
