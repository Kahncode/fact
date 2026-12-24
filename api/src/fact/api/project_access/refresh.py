"""
Reading roles from GitHub into `project_access`: at sign-in, for a webhook's people and repositories, and in the sync.

The sync skips a quiet project (`fact.api.quiet`), so the roles of the person who opens the UI are read again there
(`quiet_pairs`, `fact.api.project_access.own`): else they would age out, and its owner could not open or resume it.

GitHub is called only from here, never from a request's access check. Each pair is read with no write pending and its
answer committed at once, so no GitHub call waits with the database's write lock held. A pair GitHub could not be read
for keeps its row as it was (`AccessUnresolvedError`), so a `member` or `admin` row ages out (`rows.effective_role`).
Each home's visibility is read once per refresh. Given the sync's `budgets`, a pair whose home's installation is under
the rate floor is left for a later pass (its row as it was), so the access phase never drains the budget the issue sync
shares.
"""

from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Protocol

from fact.api.project_access.github import AccessUnresolvedError, ResponseHook, resolve
from fact.api.project_access.rows import aware, record
from fact.api.quiet import is_quiet
from fact.core.access_models import ProjectAccess, User
from fact.core.enums import AccessRole, ProjectStatus
from fact.core.github.app import GitHubApp
from fact.core.models import Project
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass
class Refreshed:
    """What a refresh did: pairs (user id, project name) read, and those GitHub could not be read for."""

    resolved: list[tuple[int, str]] = field(default_factory=list)
    unresolved: list[tuple[int, str]] = field(default_factory=list)
    finished: bool = True  # False: the time box cut it, or a home's rate budget was under the floor
    rate_floor: list[tuple[int, str]] = field(default_factory=list)  # pairs left as their home's budget was low


class RateBudgets(Protocol):
    """The sync's rate budgets (`fact.api.sync.budget.Budgets`)."""

    def low(self, repo: str, resource: str) -> bool: ...

    def hook(self, repo: str) -> ResponseHook: ...


@dataclass(frozen=True)
class Limits:
    """A refresh's limits in the sync: its time box (`passed`) and the installations' rate budgets."""

    passed: Callable[[], bool] = lambda: False
    budgets: RateBudgets | None = None


async def accessible_projects(session: AsyncSession) -> list[Project]:
    """Return the projects a person can have a role on: active, and not internal."""
    query = select(Project).where(Project.status == ProjectStatus.ACTIVE, ~Project.internal)
    return list(await session.scalars(query.order_by(Project.id)))


async def refresh_pairs(
    session: AsyncSession,
    app: GitHubApp,
    pairs: Iterable[tuple[User, Project]],
    now: Callable[[], datetime],
    limits: Limits = Limits(),
) -> Refreshed:
    """Read each user's role on each project from GitHub and store it, within `limits`; commits each answer."""
    done, homes, budgets = Refreshed(), {}, limits.budgets
    for user, project in list(pairs):
        if limits.passed():
            done.finished = False
            break
        user_id, project_id, name = user.id, project.id, project.name
        if budgets is not None and budgets.low(project.home_repo, "core"):
            done.rate_floor.append((user_id, name))
            done.finished = False
            continue
        await session.commit()  # no transaction open while GitHub answers
        hook = budgets.hook(project.home_repo) if budgets is not None else None
        try:
            role = await resolve(app, user, project, homes, hook)
        except AccessUnresolvedError:
            done.unresolved.append((user_id, name))
            continue
        await record(session, user_id, project_id, role, now())
        await session.commit()
        done.resolved.append((user_id, name))
    return done


async def due_projects(session: AsyncSession, user: User, ttl: timedelta, now: datetime) -> list[Project]:
    """Return the accessible projects whose row for `user` is missing or older than `ttl`."""
    rows = await session.scalars(select(ProjectAccess).where(ProjectAccess.user_id == user.id))
    fresh = {row.project_id for row in rows if now - aware(row.checked_at) <= ttl}
    return [project for project in await accessible_projects(session) if project.id not in fresh]


async def quiet_pairs(session: AsyncSession, user_id: int, ttl: timedelta, now: datetime) -> list[tuple[User, Project]]:
    """Return the person's `member` and `admin` rows older than `ttl` on quiet projects, which the sync does not read again."""
    query = (
        select(User, Project)
        .join(ProjectAccess, ProjectAccess.user_id == User.id)
        .join(Project, Project.id == ProjectAccess.project_id)
        .where(User.id == user_id, ProjectAccess.checked_at < now - ttl, is_quiet())
        .where(ProjectAccess.role != AccessRole.VIEWER)  # a viewer's never ages out
        .order_by(ProjectAccess.checked_at, ProjectAccess.id)
    )
    return [(user, project) for user, project in (await session.execute(query)).all()]


async def stale_pairs(
    session: AsyncSession, ttl: timedelta, now: datetime, skip: Collection[str] = ()
) -> list[tuple[User, Project]]:
    """Every row older than `ttl` of a project not in `skip`, as (user, project), the oldest `checked_at` first."""
    query = (
        select(User, Project)
        .join(ProjectAccess, ProjectAccess.user_id == User.id)
        .join(Project, Project.id == ProjectAccess.project_id)
        .where(ProjectAccess.checked_at < now - ttl, Project.name.not_in(skip))
        .order_by(ProjectAccess.checked_at, ProjectAccess.id)
    )
    return [(user, project) for user, project in (await session.execute(query)).all()]
