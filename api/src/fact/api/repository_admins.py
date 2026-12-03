"""
A project lists only repositories its admins administer (`16-decisions.md`).

A project's runs get write tokens for every repository it lists, so registering's rule (`admin` on the home,
`fact.api.home_admin`) holds for the other repositories too, read on GitHub with the App's token:

- At onboarding's `configure`, the person answering may choose only repositories they are `admin` on
  (`require_chosen_admin`); a factory admin skips it, as for registering.
- At activation and for each config version (`check_listed`), at least one of the project's admins (its effective
  `project_access` rows with role `admin`) is `admin` on each repository the version lists beyond the home and those
  already recorded, else `UnadministeredError` names them. A version that passes has its repositories recorded, so the
  next one checks only what it adds.

Only what the API admitted reaches a run (`admitted`): a run's workspace and its tokens hold the repositories its
`.fact/project.yaml` lists that are its home or recorded (`repositories` rows: activation and admitted versions), so a
version the control worker refused grants nothing even though the default branch lists it. A project on a local
checkout (`path`) is the machine owner's: its rows are read from it at start, and it is not filtered.

A repository the GitHub App does not reach has no admin it can confirm, and no token reaches it: refused too.
GitHub not answering decides nothing: `AccessUnresolvedError` (or `GitHubAppConfigError`) goes to the caller, who
refuses for now and asks again later.
"""

import asyncio
from datetime import UTC, datetime
from http import HTTPStatus

import httpx
from fact.api.auth.access import Viewer, is_factory_admin
from fact.api.home_admin import CONCURRENCY, github_login
from fact.api.project_access.github import AccessUnresolvedError, is_repository_admin
from fact.api.project_access.rows import effective_role
from fact.core.access_models import ProjectAccess, User
from fact.core.enums import AccessRole
from fact.core.github import GitHubAppConfigError, GitHubError, GitHubNotFoundError
from fact.core.github import app as github_app
from fact.core.github.app import GitHubApp
from fact.core.models import Project, Repository
from fact.core.project_config import RepositoryConfig
from fact.core.settings import ProjectRef, Settings, project_path
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

RULE = "a project lists only repositories its admins administer"


class UnadministeredError(Exception):
    """Repositories a version lists that none of the project's admins is `admin` on; the message says it whole."""

    def __init__(self, project: str, names: list[str]) -> None:
        self.names = names
        listed = ", ".join(names)
        super().__init__(
            f"none of {project}'s admins is admin on {listed} on GitHub (or the GitHub App does not reach it): {RULE}"
        )


async def _any_admin(app: GitHubApp, logins: list[str], names: list[str]) -> list[str]:
    """Return the repositories of `names` none of `logins` is `admin` on; `AccessUnresolvedError` if GitHub fails."""
    gate = asyncio.Semaphore(CONCURRENCY)

    async def admin(login: str, name: str) -> bool:
        async with gate:
            return await is_repository_admin(app, login, name)

    async def administered(name: str) -> bool:
        try:
            await app.installation_token(name)
        except GitHubNotFoundError:  # the App does not reach it: no admin can be confirmed, and no token would reach it
            return False
        except (GitHubError, httpx.HTTPError) as exc:
            raise AccessUnresolvedError from exc
        unresolved = False
        for login in logins:  # one admin is enough: stop at the first
            try:
                if await admin(login, name):
                    return True
            except AccessUnresolvedError:
                unresolved = True
        if unresolved:  # no one confirmed, and someone could not be read: GitHub decides nothing
            raise AccessUnresolvedError
        return False

    found = await asyncio.gather(*(administered(name) for name in names))
    return [name for name, ok in zip(names, found, strict=True) if not ok]


async def admin_logins(session: AsyncSession, project: Project) -> list[str]:
    """Return the GitHub logins of the project's admins whose role counts now (fail closed: a stale row does not)."""
    query = (
        select(ProjectAccess, User.github_login)
        .join(User, User.id == ProjectAccess.user_id)
        .where(ProjectAccess.project_id == project.id, ProjectAccess.role == AccessRole.ADMIN)
    )
    now = datetime.now(UTC)
    rows = (await session.execute(query)).all()
    return sorted({login for row, login in rows if login and effective_role(row, now) is AccessRole.ADMIN})


async def added(session: AsyncSession, project: Project, repositories: list[RepositoryConfig]) -> list[str]:
    """Return the repositories of `repositories` beyond the home and those the project has recorded, as listed."""
    known = {project.home_repo.lower()}
    known |= {
        n.lower()
        for n in await session.scalars(select(Repository.full_name).where(Repository.project_id == project.id))
    }
    return list(dict.fromkeys(r.full_name for r in repositories if r.full_name.lower() not in known))


async def admitted(
    session: AsyncSession, ref: ProjectRef, repositories: list[RepositoryConfig]
) -> list[RepositoryConfig]:
    """Keep the repositories of `repositories` the API admitted: the project's home and those it recorded."""
    if project_path(ref) is not None:
        return repositories
    known = {ref.home.lower()}
    project = await session.scalar(select(Project).where(func.lower(Project.name) == ref.name.lower()))
    if project is not None:
        query = select(Repository.full_name).where(Repository.project_id == project.id)
        known |= {name.lower() for name in await session.scalars(query)}
    return [r for r in repositories if r.full_name.lower() in known]


async def check_listed(
    session: AsyncSession, app: GitHubApp, project: Project, repositories: list[RepositoryConfig]
) -> None:
    """Refuse (`UnadministeredError`) a version listing a repository none of the project's admins administers."""
    names = await added(session, project, repositories)
    if not names:
        return
    logins = await admin_logins(session, project)
    refused = await _any_admin(app, logins, names) if logins else names
    if refused:
        raise UnadministeredError(project.name, refused)


async def require_chosen_admin(session: AsyncSession, settings: Settings, viewer: Viewer, names: list[str]) -> None:
    """
    Refuse (422, naming it) a repository chosen at `configure` the person is not `admin` on; a factory admin skips.

    503 when GitHub cannot say now: the person answers again.
    """
    if not names or is_factory_admin(viewer):
        return
    login = await github_login(session, viewer)
    if login is None:
        detail = f"Choosing {', '.join(names)} needs admin on it on GitHub: sign in with GitHub"
        raise HTTPException(HTTPStatus.UNPROCESSABLE_CONTENT, detail)
    try:
        refused = await _any_admin(github_app.shared_app(settings), [login], names)
    except AccessUnresolvedError, GitHubAppConfigError:
        detail = f"GitHub could not confirm that {login} is admin on {', '.join(names)} now: try again"
        raise HTTPException(HTTPStatus.SERVICE_UNAVAILABLE, detail) from None
    if refused:
        detail = f"{login} is not admin on {', '.join(refused)} on GitHub: {RULE}"
        raise HTTPException(HTTPStatus.UNPROCESSABLE_CONTENT, detail)
