"""
Reading roles from GitHub into `project_access`: at sign-in, for a webhook's people and repositories, and in the sync.

GitHub is called only from here, never from a request's access check. Each pair is read with no write pending and its
answer committed at once, so no GitHub call waits with the database's write lock held. A pair GitHub could not be read
for keeps its row as it was (`AccessUnresolvedError`), so a `member` or `admin` row ages out (`rows.effective_role`).
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from fact.api.project_access.github import AccessUnresolvedError, resolve
from fact.api.project_access.rows import aware, record
from fact.core.access_models import ProjectAccess, User
from fact.core.enums import ProjectStatus
from fact.core.github.app import GitHubApp
from fact.core.models import Project
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass
class Refreshed:
    """What a refresh did: pairs (user id, project name) read, and those GitHub could not be read for."""

    resolved: list[tuple[int, str]] = field(default_factory=list)
    unresolved: list[tuple[int, str]] = field(default_factory=list)
    finished: bool = True  # False: the time box cut it


async def accessible_projects(session: AsyncSession) -> list[Project]:
    """Return the projects a person can have a role on: active, and not the factory's own (internal)."""
    query = select(Project).where(Project.status == ProjectStatus.ACTIVE, Project.internal.is_(False))
    return list(await session.scalars(query.order_by(Project.id)))


async def refresh_pairs(
    session: AsyncSession,
    app: GitHubApp,
    pairs: Iterable[tuple[User, Project]],
    now: Callable[[], datetime],
    passed: Callable[[], bool] = lambda: False,
) -> Refreshed:
    """Read each user's role on each project from GitHub and store it, until `passed`; commits each answer."""
    done = Refreshed()
    for user, project in list(pairs):
        if passed():
            done.finished = False
            break
        user_id, project_id, name = user.id, project.id, project.name
        await session.commit()  # no transaction open while GitHub answers
        try:
            role = await resolve(app, user, project)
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


async def stale_pairs(session: AsyncSession, ttl: timedelta, now: datetime) -> list[tuple[User, Project]]:
    """Every row older than `ttl`, as (user, project), the oldest `checked_at` first."""
    query = (
        select(User, Project)
        .join(ProjectAccess, ProjectAccess.user_id == User.id)
        .join(Project, Project.id == ProjectAccess.project_id)
        .where(ProjectAccess.checked_at < now - ttl)
        .order_by(ProjectAccess.checked_at, ProjectAccess.id)
    )
    return [(user, project) for user, project in (await session.execute(query)).all()]
