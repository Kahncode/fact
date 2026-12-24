"""
The Inbox items of a project's problems kept here (`fact.api.project_problems`: case 1's own read, 4, 7, 8, 9 and 10).

Created while the case lasts (reopened when it comes back), resolved once it passes; the task sync's pass keeps every
project's (`keep_all`), and the events that change them keep their project's at once (`keep_soon`).

The same pass sends a project's daily budget warning (`warn_budget`): once its spend of the day reaches 80% of its
budget, one `budget_warning` item a day, keyed `budget_warning:<project>:<UTC day>`; it only informs.
"""

from collections.abc import Collection, Iterable

from fact.api.analytics_tasks import Resolution, inbox_items_resolved
from fact.api.project_problem_state import state_of
from fact.api.project_problems import KEPT, KEPT_PREFIXES, KEPT_TYPES, ProjectProblem, is_kept, problems_of
from fact.core.budget import DaySpend
from fact.core.enums import NotificationSeverity, NotificationType, ProjectStatus
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Notification, Project
from fact.core.settings import Settings
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

log = get_logger(__name__)


async def keep_notifications(session: AsyncSession, project: Project, problems: list[ProjectProblem]) -> None:
    """
    Keep the Inbox items kept here (`is_kept`) in step with `problems`; the caller commits.

    Each problem has its item, reopened when it was resolved and comes back; each item kept here whose problem passed
    is resolved (never a worker's refusal, though one of them shares its type).
    """
    wanted = {p.dedupe_key: p for p in problems if is_kept(p) and p.dedupe_key}
    open_items = await session.scalars(
        select(Notification).where(
            Notification.project_id == project.id,
            Notification.notification_type.in_(KEPT_TYPES),
            or_(*(Notification.dedupe_key.startswith(prefix, autoescape=True) for prefix in KEPT_PREFIXES)),
            Notification.resolved_at.is_(None),
        )
    )
    now = utcnow()
    for item in open_items:
        if item.dedupe_key not in wanted:
            item.resolved_at = now
            inbox_items_resolved(
                session, [(item.project_id, item.notification_type, item.created_at)], Resolution.BY_ITSELF
            )
    for key, problem in wanted.items():
        item = await session.scalar(select(Notification).where(Notification.dedupe_key == key))
        if item is None:
            session.add(
                Notification(
                    project_id=project.id,
                    notification_type=KEPT[problem.case],
                    severity=problem.severity,
                    title=problem.title[:300],
                    body=problem.detail,
                    dedupe_key=key,
                    refusal=_refusal(problem),
                )
            )
            continue
        if item.resolved_at is not None:  # it came back: in the inbox again, as now
            item.resolved_at, item.read_at, item.created_at = None, None, now
        item.title, item.severity = problem.title[:300], problem.severity
        item.body, item.refusal = problem.detail, _refusal(problem)


def _refusal(problem: ProjectProblem) -> dict[str, object] | None:
    return problem.refusal.model_dump(mode="json") if problem.refusal is not None else None


async def warn_budget(session: AsyncSession, project: Project, spend: DaySpend | None) -> None:
    """Send the project's daily budget warning once its spend of the day reaches 80%: once a day; the caller commits."""
    if spend is None or not spend.warned or spend.budget_usd is None:
        return
    key = f"{NotificationType.BUDGET_WARNING}:{project.name}:{spend.day.isoformat()}"
    if await session.scalar(select(Notification.id).where(Notification.dedupe_key == key)) is not None:
        return
    share = round(spend.spent_usd / spend.budget_usd * 100) if spend.budget_usd else 100
    unknown = f" {spend.unknown_steps} steps reported no cost and count nothing." if spend.unknown_steps else ""
    session.add(
        Notification(
            project_id=project.id,
            notification_type=NotificationType.BUDGET_WARNING,
            severity=NotificationSeverity.WARNING,
            title=f"{project.name} spent {share}% of its daily budget today",
            body=(
                f"${spend.spent_usd:.2f} of ${spend.budget_usd:.2f} since 00:00 UTC. At the budget, no new task starts"
                f" and runs in progress hold until 00:00 UTC.{unknown}"
            ),
            dedupe_key=key,
        )
    )


async def keep_project(settings: Settings, session: AsyncSession, project: Project) -> None:
    """Keep one project's Inbox items of its problems and its daily budget warning, and commit."""
    problems: list[ProjectProblem] = []
    if project.status != ProjectStatus.ONBOARDING:
        state = await state_of(settings, session, project)
        problems = problems_of(state)
        await warn_budget(session, project, state.spend)
    await keep_notifications(session, project, problems)
    await session.commit()


async def keep_all(settings: Settings, session: AsyncSession, skip: Collection[str] = ()) -> None:
    """Keep the Inbox items of every project not in `skip` (the task sync's pass): one failing never stops the others."""
    for project in list(await session.scalars(select(Project).where(Project.name.not_in(skip)).order_by(Project.id))):
        try:
            await keep_project(settings, session, project)
        except Exception as exc:  # noqa: BLE001 - its config unreadable, a race: the next pass
            await session.rollback()
            log.warning("project_problems_not_kept", project=project.name, error=str(exc))


async def keep_soon(settings: Settings, sessions: async_sessionmaker[AsyncSession], names: Iterable[str]) -> None:
    """Keep the named projects' Inbox items now, after an event that changes them (a background task): best effort."""
    async with sessions() as session:
        for name in sorted(set(names)):
            project = await session.scalar(select(Project).where(Project.name == name))
            if project is None:
                continue
            try:
                await keep_project(settings, session, project)
            except Exception as exc:  # noqa: BLE001 - the next sync pass keeps them
                await session.rollback()
                log.warning("project_problems_not_kept", project=name, error=str(exc))
