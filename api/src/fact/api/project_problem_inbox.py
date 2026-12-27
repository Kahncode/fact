"""
Keeping a project's problems (`fact.api.project_problems`) as stored notifications, which no Inbox lists.

Each problem's item exists while its case lasts (reopened when it comes back) and is resolved once it passes; a worker's
refusal is its own notification, which the worker resolves, and only gets the problem's title and severity here. So
every reader has the severity the banner computes. The task sync's pass keeps every project's (`keep_all`), and the
events that change them keep their project's at once (`keep_soon`).

The same pass sends a project's daily budget warning (`warn_budget`): once its spend of the day reaches 80% of its
budget, one `budget_warning` item a day, keyed `budget_warning:<project>:<UTC day>`; it only informs, in the Inbox.
"""

from collections.abc import Collection, Iterable

from fact.api.analytics_tasks import Resolution, inbox_items_resolved
from fact.api.project_problem_items import KEPT, KEPT_PREFIXES, RUNNER_HELD, is_kept, is_problem, machine_of
from fact.api.project_problem_model import ProblemCase, ProjectProblem
from fact.api.project_problem_state import state_of
from fact.api.project_problems import problems_of
from fact.api.quiet import is_quiet
from fact.core.budget import DaySpend
from fact.core.enums import NotificationSeverity, NotificationType, ProjectStatus
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Notification, Project
from fact.core.settings import Settings
from sqlalchemy import and_, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

log = get_logger(__name__)

TITLE_MAX = 300  # `notifications.title`


async def keep_notifications(session: AsyncSession, project: Project, problems: list[ProjectProblem]) -> None:
    """
    Keep the project's stored problems in step with `problems`; the caller commits.

    Those kept here (`is_kept`) are created, reopened when they come back and resolved once they pass. A worker's
    refusal is only given its problem's title and severity.
    """
    wanted = {p.dedupe_key: p for p in problems if is_kept(p) and p.dedupe_key}
    refusals = {p.dedupe_key: p for p in problems if not is_kept(p) and p.dedupe_key}
    machines = {p.machine_id: p for p in problems if p.case == ProblemCase.RUNNER_PROBLEM}
    open_items = await session.scalars(
        select(Notification).where(
            Notification.project_id == project.id, Notification.resolved_at.is_(None), is_problem()
        )
    )
    now = utcnow()
    for item in open_items:
        if item.dedupe_key.startswith(KEPT_PREFIXES):
            if item.dedupe_key not in wanted:
                item.resolved_at = now
                inbox_items_resolved(
                    session, [(item.project_id, item.notification_type, item.created_at)], Resolution.BY_ITSELF
                )
        # a machine refused for a second cause is the same problem
        elif said := refusals.get(item.dedupe_key) or machines.get(machine_of(item.dedupe_key)):
            item.title, item.severity = said.headline[:TITLE_MAX], said.severity
    for key, problem in wanted.items():
        item = await session.scalar(select(Notification).where(Notification.dedupe_key == key))
        if item is None:
            session.add(
                Notification(
                    project_id=project.id,
                    notification_type=KEPT[problem.case],
                    severity=problem.severity,
                    title=problem.headline[:TITLE_MAX],
                    body=problem.detail,
                    dedupe_key=key,
                    refusal=_refusal(problem),
                )
            )
            continue
        if item.resolved_at is not None:  # it came back: open again, as now
            item.resolved_at, item.read_at, item.created_at = None, None, now
        item.title, item.severity = problem.headline[:TITLE_MAX], problem.severity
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
    """Keep one project's stored problems and its daily budget warning, and commit."""
    problems: list[ProjectProblem] = []
    if project.status != ProjectStatus.ONBOARDING:
        state = await state_of(settings, session, project)
        problems = problems_of(state)
        await warn_budget(session, project, state.spend)
    await keep_notifications(session, project, problems)
    await session.commit()


async def keep_all(settings: Settings, session: AsyncSession, skip: Collection[str] = ()) -> None:
    """
    Keep the stored problems of every project not in `skip` (the task sync's pass): one failing never stops the others.

    A project that fell quiet with a problem of its runners open is kept once more: they serve it no more, as they
    should, so the problem passes.
    """
    of_runners = or_(
        Notification.notification_type == NotificationType.NO_RUNNER,
        Notification.dedupe_key.startswith(RUNNER_HELD, autoescape=True),
    )
    left = exists().where(Notification.project_id == Project.id, Notification.resolved_at.is_(None), of_runners)
    kept = or_(Project.name.not_in(skip), and_(is_quiet(), left))
    for project in list(await session.scalars(select(Project).where(kept).order_by(Project.id))):
        try:
            await keep_project(settings, session, project)
        except Exception as exc:  # noqa: BLE001 - its config unreadable, a race: the next pass
            await session.rollback()
            log.warning("project_problems_not_kept", project=project.name, error=str(exc))


async def keep_soon(settings: Settings, sessions: async_sessionmaker[AsyncSession], names: Iterable[str]) -> None:
    """Keep the named projects' stored problems now, after an event that changes them (a background task): best effort."""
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
