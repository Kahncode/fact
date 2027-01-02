"""
Human actions per day (`docs/spec/ui-insights.md`, Insights), of one project.

The notifications that ask a person to act (`HUMAN_ACTION_NOTIFICATION_TYPES`): opened on the day created, resolved on the
day resolved, and outstanding at the end of each day. A project's problem is none: its banner shows it, no Inbox does.
The informational notification types (`INFORMATIONAL_NOTIFICATION_TYPES`: a failed run, a step's notice) ask nothing.
"""

from collections import Counter
from datetime import timedelta

from fact.api.insight_periods import Period, day_start
from fact.api.insight_schemas import DayActions
from fact.api.project_problem_items import is_problem
from fact.core.enums import NotificationType
from fact.core.models import Notification
from sqlalchemy import not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

HUMAN_ACTION_NOTIFICATION_TYPES = (
    NotificationType.GATE_WAITING,
    NotificationType.PRS_READY,
    NotificationType.DEPLOYMENT_APPROVAL,
    NotificationType.TASK_HELD,
    NotificationType.ERROR,
)


async def action_days(session: AsyncSession, project_id: int, period: Period) -> list[DayActions]:
    """Count the human actions opened and resolved on each day, and those still open at its end."""
    query = select(Notification.created_at, Notification.resolved_at).where(
        Notification.notification_type.in_(HUMAN_ACTION_NOTIFICATION_TYPES),
        not_(is_problem()),
        Notification.created_at < period.end,
        or_(Notification.resolved_at.is_(None), Notification.resolved_at >= period.start),
        Notification.project_id == project_id,
    )
    found = (await session.execute(query)).all()  # read back as aware UTC (`UTCDateTime`)
    opened = Counter(created.date() for created, _ in found)
    resolved = Counter(done.date() for _, done in found if done is not None)
    days = []
    for day in period.days():
        end = day_start(day + timedelta(days=1))
        outstanding = sum(1 for created, done in found if created < end and (done is None or done >= end))
        days.append(DayActions(day=day, opened=opened[day], resolved=resolved[day], outstanding=outstanding))
    return days
