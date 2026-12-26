"""Reading a project's problems from the database: the state they come from (`fact.api.project_problems`)."""

from fact.api.budgets import held_spends
from fact.api.pool_loads import pool_loads
from fact.api.pools import read_member
from fact.api.project_problem_model import RedBranch
from fact.api.project_problems import ProblemState, ProjectProblem, is_kept, problems_of
from fact.api.projects import ref_of
from fact.api.quiet import OpenWork, open_work, project_is_quiet
from fact.api.repository_confirmations import usable
from fact.core.branch_check_models import BranchChecks
from fact.core.enums import NotificationType, ProjectStatus
from fact.core.models import Notification, Project, Repository
from fact.core.refusals import FACTORY_REFUSED
from fact.core.settings import Settings
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


async def _notifications(session: AsyncSession, project: Project) -> list[Notification]:
    """Return the project's open refusals, and the open factory refusals naming it (`Refusal.project`)."""
    query = select(Notification).where(
        Notification.resolved_at.is_(None),
        Notification.notification_type.in_([NotificationType.ERROR, NotificationType.RUNNER_PROBLEM]),
    )
    own = await session.scalars(query.where(Notification.project_id == project.id).order_by(Notification.id.desc()))
    factory = await session.scalars(
        query.where(Notification.project_id.is_(None), Notification.dedupe_key.startswith(FACTORY_REFUSED))
    )
    naming = [n for n in factory if (n.refusal or {}).get("project") == project.name]
    return [*own, *naming]


async def _red_branches(session: AsyncSession, project: Project) -> list[RedBranch]:
    """Return the project's repositories whose default branch is red, as last recorded: never GitHub."""
    rows = await session.execute(
        select(Repository.full_name, BranchChecks)
        .join(BranchChecks, BranchChecks.full_name == func.lower(Repository.full_name))
        .join(Project, Project.id == Repository.project_id)
        .where(Repository.project_id == project.id, usable(), BranchChecks.red.is_(True))
        .order_by(Repository.full_name)
    )
    return [RedBranch(repo, row.branch, row.sha, list(row.failed or [])) for repo, row in rows.all()]


async def _home_branch(session: AsyncSession, project: Project) -> str:
    """Return the home's default branch, as the project registers it (`main` when it registers none)."""
    query = select(Repository.default_branch).where(
        Repository.project_id == project.id, func.lower(Repository.full_name) == project.home_repo.lower()
    )
    return await session.scalar(query) or "main"


async def state_of(settings: Settings, session: AsyncSession, project: Project) -> ProblemState:
    """Read what the project's problems come from: its config, its pools' runners and pauses, its open refusals."""
    member = await read_member(settings, ref_of(project), paused=project.paused)
    return ProblemState(
        project=project.name,
        home_repo=project.home_repo,
        home_branch=await _home_branch(session, project),
        paused=project.paused,
        quiet=await project_is_quiet(session, project.name),
        open_work=await open_work(session, project.id) if project.paused else OpenWork(),
        incompatible=member.incompatible,
        factory_problem=member.factory_problem,
        pools=await pool_loads(session, member.pools),
        notifications=await _notifications(session, project),
        config_error=member.config_error,
        red_branches=await _red_branches(session, project),
        spend=(await held_spends(session, {project.name: member.budget_usd})).get(project.name),
    )


async def project_problems(settings: Settings, session: AsyncSession, project: Project) -> list[ProjectProblem]:
    """Return the project's problems, each with its Inbox item once there is one; none for a project still onboarding."""
    if project.status == ProjectStatus.ONBOARDING:
        return []
    problems = problems_of(await state_of(settings, session, project))
    kept = [p.dedupe_key for p in problems if is_kept(p) and p.dedupe_key]
    if kept:
        rows = await session.execute(
            select(Notification.dedupe_key, Notification.id).where(
                Notification.dedupe_key.in_(kept), Notification.resolved_at.is_(None)
            )
        )
        ids: dict[str, int] = {str(key): int(found) for key, found in rows.all()}
        problems = [p.model_copy(update={"notification_id": ids.get(p.dedupe_key or "")}) for p in problems]
    return problems
