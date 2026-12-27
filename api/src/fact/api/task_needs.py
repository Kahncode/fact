"""
What a task or a run needs from a person, as far as fact knows, for the task's page and the run's page.

The newest open notification of the task (its own, such as the hold of a task fact did not hold, or one of its runs')
or of the run that asks for something: every notification type but the informational ones (`INFORMATIONAL_NOTIFICATION_TYPES`). Both pages
render it with the inbox's Needs you card.
"""

from fact.api.human_needs import ItemNeed, gate_id_of, human_needs
from fact.api.run_schemas import TaskNeeds
from fact.core.enums import INFORMATIONAL_NOTIFICATION_TYPES, NotificationType
from fact.core.models import Notification
from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

# named, not "all but the informational": an older row may hold a type fact no longer has, which `TaskNeeds` cannot show
_ASKING = [each for each in NotificationType if each not in INFORMATIONAL_NOTIFICATION_TYPES]


def _needs(found: Notification, need: ItemNeed) -> TaskNeeds:
    return TaskNeeds(
        notification_id=found.id,
        run_id=found.run_id,
        notification_type=found.notification_type,
        title=found.title,
        body=found.body,
        task_key=found.task_key,
        link=found.link,
        gate_id=gate_id_of(found),
        held_reason=found.held_reason,
        review_reasons=found.review_reasons,
        **need._asdict(),
    )


async def _newest(session: AsyncSession, about: ColumnElement[bool]) -> TaskNeeds | None:
    query = (
        select(Notification)
        .where(
            about,
            Notification.resolved_at.is_(None),
            Notification.notification_type.in_(_ASKING),
        )
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(1)
    )
    found = await session.scalar(query)
    if found is None:
        return None
    return _needs(found, (await human_needs(session, [found])).get(found.id, ItemNeed()))


async def task_needs(session: AsyncSession, task_key: str, run_ids: list[str]) -> TaskNeeds | None:
    """Return what the task or these runs of it need from a person; None when nothing asks."""
    return await _newest(
        session, or_(func.lower(Notification.task_key) == task_key.lower(), Notification.run_id.in_(run_ids))
    )


async def run_needs(session: AsyncSession, run_id: str) -> TaskNeeds | None:
    """Return what the run needs from a person; None when nothing asks."""
    return await _newest(session, Notification.run_id == run_id)
