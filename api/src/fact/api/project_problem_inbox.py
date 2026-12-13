"""
The Inbox items of a project's problems that are kept here (`fact.api.project_problems`, cases 4, 7, 8 and 9).

Created while the case lasts (reopened when it comes back), resolved once it passes; the task sync's pass keeps every
project's (`keep_all`), and the events that change them keep their project's at once (`keep_soon`).
"""

from collections.abc import Iterable

from fact.api.project_problem_state import state_of
from fact.api.project_problems import KEPT, KEPT_TYPES, ProjectProblem, problems_of
from fact.core.enums import ProjectStatus
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Notification, Project
from fact.core.settings import Settings
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

log = get_logger(__name__)


async def keep_notifications(session: AsyncSession, project: Project, problems: list[ProjectProblem]) -> None:
    """
    Keep the Inbox items of cases 4, 7, 8 and 9 in step with `problems`; the caller commits.

    Each problem has its item, reopened when it was resolved and comes back; each item of those types whose problem
    passed is resolved.
    """
    wanted = {p.dedupe_key: p for p in problems if p.case in KEPT and p.dedupe_key}
    open_items = await session.scalars(
        select(Notification).where(
            Notification.project_id == project.id,
            Notification.notification_type.in_(KEPT_TYPES),
            Notification.resolved_at.is_(None),
        )
    )
    now = utcnow()
    for item in open_items:
        if item.dedupe_key not in wanted:
            item.resolved_at = now
    for key, problem in wanted.items():
        item = await session.scalar(select(Notification).where(Notification.dedupe_key == key))
        if item is None:
            session.add(
                Notification(
                    project_id=project.id,
                    notification_type=KEPT[problem.case],
                    severity=problem.severity,
                    title=problem.title[:300],
                    body="",
                    dedupe_key=key,
                )
            )
            continue
        if item.resolved_at is not None:  # it came back: in the inbox again, as now
            item.resolved_at, item.read_at, item.created_at = None, None, now
        item.title, item.severity = problem.title[:300], problem.severity


async def keep_project(settings: Settings, session: AsyncSession, project: Project) -> None:
    """Keep one project's Inbox items of its problems, and commit."""
    problems = (
        [] if project.status == ProjectStatus.ONBOARDING else problems_of(await state_of(settings, session, project))
    )
    await keep_notifications(session, project, problems)
    await session.commit()


async def keep_all(settings: Settings, session: AsyncSession) -> None:
    """Keep every project's Inbox items of its problems (the task sync's pass): one failing never stops the others."""
    for project in list(await session.scalars(select(Project).order_by(Project.id))):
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
