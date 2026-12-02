"""
Registering a project needs `admin` on its home repository (`16-decisions.md`, Access comes from GitHub, one way).

There is no `project_access` row before the project exists, so the person's permission is read from GitHub at that
moment with their GitHub login (`project_access.github.is_repository_admin`), never stored. A factory admin and the
factory's own service skip it. GitHub not answering is a refusal too: fail closed.
"""

import asyncio
from http import HTTPStatus

from fact.api.auth.access import Viewer, is_factory_admin
from fact.api.project_access.github import AccessUnresolvedError, is_repository_admin
from fact.core.access_models import User
from fact.core.github import GitHubAppConfigError
from fact.core.github import app as github_app
from fact.core.github.app import GitHubApp
from fact.core.settings import Settings
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

CONCURRENCY = 8  # permission reads at once when filtering the App's repositories


async def github_login(session: AsyncSession, viewer: Viewer) -> str | None:
    """Return the person's GitHub login, None without one (an email sign-in, the service)."""
    if viewer.user_id is None:
        return None
    return await session.scalar(select(User.github_login).where(User.id == viewer.user_id))


async def require_home_admin(session: AsyncSession, settings: Settings, viewer: Viewer, home: str) -> None:
    """Refuse (403) a person who is not `admin` on `home` now, by GitHub; a factory admin passes."""
    if is_factory_admin(viewer):
        return
    login = await github_login(session, viewer)
    refused = f"Registering a project needs admin on {home} on GitHub"
    if login is None:
        raise HTTPException(HTTPStatus.FORBIDDEN, f"{refused}: sign in with GitHub")
    try:
        admin = await is_repository_admin(github_app.shared_app(settings), login, home)
    except AccessUnresolvedError, GitHubAppConfigError:
        raise HTTPException(HTTPStatus.FORBIDDEN, f"{refused}, and GitHub could not confirm it now") from None
    if not admin:
        raise HTTPException(HTTPStatus.FORBIDDEN, f"{refused}, which {login} does not have")


async def admin_homes(session: AsyncSession, app: GitHubApp, viewer: Viewer, names: list[str]) -> list[str]:
    """Return the repositories of `names` the viewer may register a project on: all for a factory admin."""
    if is_factory_admin(viewer):
        return names
    login = await github_login(session, viewer)
    if login is None:
        return []
    gate = asyncio.Semaphore(CONCURRENCY)

    async def admin(name: str) -> bool:
        async with gate:
            try:
                return await is_repository_admin(app, login, name)
            except AccessUnresolvedError:
                return False

    found = await asyncio.gather(*(admin(name) for name in names))
    return [name for name, ok in zip(names, found, strict=True) if ok]
