"""
A collaborator or team event: read again from GitHub the roles of the people and repositories it names.

`member` (a collaborator added, edited or removed on a repository) reads that person's role on the projects homed
there; `membership` (a person added to or removed from a team) reads that person's role on every accessible project;
`team` and `team_add` with a repository read every known GitHub user's role on the projects homed there, and without one
(a team created, edited or deleted) read every stored row again. A removal (`removed`, `removed_from_repository`)
first deletes the rows it names, at once, then reads them again, so a person who keeps access another way (a team, the
organization) gets their row back and a GitHub outage leaves them out, never in. Only people who signed in (`users`)
are read; the others are read at their sign-in. Reading again is idempotent, so a repeated delivery is harmless.
"""

from datetime import UTC, datetime

from fact.api.project_access import accessible_projects, refresh_pairs
from fact.api.webhooks.payloads import Payload, repository
from fact.core.access_models import ProjectAccess, User
from fact.core.github import GitHubAppConfigError
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.models import Project
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

ACCESS_EVENTS = frozenset({"member", "membership", "team", "team_add"})
REMOVALS = frozenset({"removed", "removed_from_repository"})

log = get_logger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


async def _member(session: AsyncSession, payload: Payload) -> list[User]:
    """Return the signed-in users the delivery's `member` is, by GitHub id, else by login."""
    member = payload.get("member")
    if not isinstance(member, dict):
        return []
    if isinstance(member.get("id"), int):
        found = list(await session.scalars(select(User).where(User.github_id == member["id"])))
        if found:
            return found
    login = member.get("login")
    if not isinstance(login, str) or not login:
        return []
    return list(await session.scalars(select(User).where(func.lower(User.github_login) == login.lower())))


async def _homed(session: AsyncSession, repo: str) -> list[Project]:
    return [p for p in await accessible_projects(session) if p.home_repo.lower() == repo.lower()]


async def _pairs(session: AsyncSession, event: str, payload: Payload) -> list[tuple[User, Project]]:
    """Return the (user, project) pairs the delivery names."""
    repo = repository(payload)
    if event in {"member", "membership"}:
        users = await _member(session, payload)
        projects = await (_homed(session, repo) if event == "member" and repo else accessible_projects(session))
        return [(user, project) for user in users for project in projects]
    if repo is not None:
        users = list(await session.scalars(select(User).where(User.github_login.is_not(None))))
        return [(user, project) for user in users for project in await _homed(session, repo)]
    query = select(User, Project).join(ProjectAccess, ProjectAccess.user_id == User.id)
    rows = await session.execute(query.join(Project, Project.id == ProjectAccess.project_id))
    return [(user, project) for user, project in rows.all()]


async def _delete(session: AsyncSession, pairs: list[tuple[User, Project]]) -> None:
    for user, project in pairs:
        mine = (ProjectAccess.user_id == user.id) & (ProjectAccess.project_id == project.id)
        await session.execute(delete(ProjectAccess).where(mine))
    await session.commit()


async def on_access_event(state: State, event: str, payload: Payload) -> None:
    """Delete what a removal names, then read the named roles again from GitHub."""
    async with state.sessions() as session:
        pairs = await _pairs(session, event, payload)
        if not pairs:
            return
        if payload.get("action") in REMOVALS:
            await _delete(session, pairs)
        try:
            app = github_app.shared_app(state.settings)
        except GitHubAppConfigError as exc:
            log.warning("webhook_access_without_github", github_event=event, error=str(exc))
            return
        done = await refresh_pairs(session, app, pairs, _now)
    log.info("webhook_access", github_event=event, resolved=done.resolved, unresolved=done.unresolved)
