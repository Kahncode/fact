"""
Cost per day and human actions per day (`docs/spec/11-ui-and-notifications.md`, Insights), of one project or every one.

- Cost per day: each finished step's reported cost on the UTC day it ended, whenever its run was created; a step that
  ran an agent without reporting a cost counts on its day as unknown, never as 0 (as `fact.api.run_totals` does).
- Human actions: the notifications that ask a person to act (`HUMAN_ACTION_NOTIFICATION_TYPES`): opened on the day created,
  resolved on the day resolved, and outstanding at the end of each day (at the window's end for its last day).
  The informational notification types (`INFORMATIONAL_NOTIFICATION_TYPES`: a run finished or failed, a step's notice) ask nothing.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from fact.api.insight_schemas import DayActions, DayCost
from fact.api.run_predicates import counts_for
from fact.core.enums import NotificationType, StepStatus
from fact.core.models import Notification, Run, Step
from sqlalchemy import or_, select

if TYPE_CHECKING:
    from fact.api.insights import Window
    from sqlalchemy.ext.asyncio import AsyncSession

HUMAN_ACTION_NOTIFICATION_TYPES = (
    NotificationType.GATE_WAITING,
    NotificationType.PRS_READY,
    NotificationType.TASK_HELD,
    NotificationType.ERROR,
)


async def cost_days(session: AsyncSession, window: Window, *, project_id: int | None) -> list[DayCost]:
    """Sum the known cost of the steps that ended on each day of the window, count those that reported none and their runs."""
    query = (
        select(Step.ended_at, Step.cost_usd, Step.run_id)
        .where(
            Step.status == StepStatus.FINISHED,
            Step.ended_at >= window.start,
            Step.ended_at < window.end,
            or_(Step.cost_usd.is_not(None), Step.harness.is_not(None)),
        )
        .join(Run, Run.id == Step.run_id)
    )
    if project_id is not None:
        query = query.where(counts_for(project_id))
    cost: dict[date, Decimal] = defaultdict(Decimal)
    unknown: dict[date, int] = defaultdict(int)
    runs: dict[date, set[str]] = defaultdict(set)
    for ended_at, usd, run_id in (await session.execute(query)).all():
        day = ended_at.date()
        runs[day].add(run_id)
        if usd is None:
            unknown[day] += 1
        else:
            cost[day] += usd
    return [
        DayCost(day=day, cost_usd=cost[day], cost_unknown_steps=unknown[day], runs=len(runs[day]))
        for day in window.days()
    ]


def _day_end(day: date, window: Window) -> datetime:
    return min(datetime.combine(day + timedelta(days=1), time(), tzinfo=UTC), window.end)


async def action_days(session: AsyncSession, window: Window, *, project_id: int | None) -> list[DayActions]:
    """Count the human actions opened and resolved on each day, and those still open at its end."""
    query = select(Notification.created_at, Notification.resolved_at).where(
        Notification.notification_type.in_(HUMAN_ACTION_NOTIFICATION_TYPES),
        Notification.created_at < window.end,
        or_(Notification.resolved_at.is_(None), Notification.resolved_at >= window.start),
    )
    if project_id is not None:
        query = query.where(Notification.project_id == project_id)
    found = (await session.execute(query)).all()  # read back as aware UTC (`UTCDateTime`)
    opened = Counter(created.date() for created, _ in found)
    resolved = Counter(done.date() for _, done in found if done is not None)
    days = []
    for day in window.days():
        end = _day_end(day, window)
        outstanding = sum(1 for created, done in found if created < end and (done is None or done >= end))
        days.append(DayActions(day=day, opened=opened[day], resolved=resolved[day], outstanding=outstanding))
    return days
