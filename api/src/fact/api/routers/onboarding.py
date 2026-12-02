"""
New project: the repositories the GitHub App reaches, to pick the new project's home from.

`GET /github/repositories` lists every repository the App's installations reach, each with the project whose home it
is, if one is registered. Creating the project starts its onboarding (`POST /projects`,
`fact.api.routers.project_onboarding`).
"""

from typing import Annotated

import httpx
from fact.api.auth import USER
from fact.api.auth.policy import factory_admin
from fact.api.deps import get_session
from fact.core.github import GitHubAppConfigError, GitHubError
from fact.core.github import app as github_app
from fact.core.models import Project
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER, factory_admin()])

Session = Annotated[AsyncSession, Depends(get_session)]


class ReachableRepository(BaseModel):
    full_name: str
    project: str | None = None  # the registered project whose home it is


class ReachableRepositories(BaseModel):
    app_slug: str | None = None
    install_url: str | None = None  # where to install the App on more repositories
    repositories: list[ReachableRepository] = []
    error: str | None = None  # the App itself cannot be used (not configured, GitHub unreachable)


async def _projects_by_home(session: AsyncSession) -> dict[str, str]:
    rows = await session.execute(select(func.lower(Project.home_repo), Project.name))
    return dict(rows.all())


@router.get("/github/repositories")
async def reachable_repositories(request: Request, session: Session) -> ReachableRepositories:
    """Every repository the GitHub App can reach, to pick a new project's home from."""
    try:
        app = github_app.shared_app(request.app.state.settings)
        info = await app.app_info()
        names = await app.reachable_repositories()
    except GitHubAppConfigError as exc:
        return ReachableRepositories(error=f"the GitHub App is not configured: {exc}")
    except (GitHubError, httpx.HTTPError) as exc:
        return ReachableRepositories(error=f"cannot list the App's repositories: {exc}")
    homes = await _projects_by_home(session)
    return ReachableRepositories(
        app_slug=info.slug,
        install_url=f"https://github.com/apps/{info.slug}/installations/new",
        repositories=[ReachableRepository(full_name=n, project=homes.get(n.lower())) for n in names],
    )
