"""
New project: the repositories the GitHub App reaches, to pick the new project's home from.

`GET /github/repositories` lists the repositories the App's installations reach that the person may register a project
on (`admin` on GitHub, read now, `fact.api.home_admin`; a factory admin sees every one), each with the project whose
home it is, if one is registered. `GET /github/repositories/{owner}/{name}/config` says whether a repository's default
branch has `.fact/project.yaml` (`fact.api.project_home.has_project_file`), so New project asks the template's options
only for one that has none (422 when the App cannot read it, or for a person not `admin` on it, whom the list leaves out). Creating the project starts its onboarding (`POST /projects`,
`fact.api.routers.project_onboarding`).
"""

from typing import Annotated

import httpx
from fact.api.auth import USER
from fact.api.auth.policy import home_admin
from fact.api.deps import get_session
from fact.api.home_admin import admin_homes
from fact.api.project_home import HomeError, has_project_file
from fact.core.github import GitHubAppConfigError, GitHubError
from fact.core.github import app as github_app
from fact.core.github.app_models import install_url
from fact.core.models import Project
from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER, home_admin()])

Session = Annotated[AsyncSession, Depends(get_session)]
Name = Annotated[str, Path(max_length=100, pattern=r"^[A-Za-z0-9_.-]+$")]


class ReachableRepository(BaseModel):
    full_name: str
    project: str | None = None  # the registered project whose home it is


class ReachableRepositories(BaseModel):
    app_slug: str | None = None
    install_url: str | None = None  # where to install the App on more repositories
    repositories: list[ReachableRepository] = []
    error: str | None = None  # the App itself cannot be used (not configured, GitHub unreachable)


class RepositoryConfig(BaseModel):
    full_name: str
    has_config: bool  # its default branch has `.fact/project.yaml`: New project asks none of the template's options


async def _projects_by_home(session: AsyncSession) -> dict[str, str]:
    rows = await session.execute(select(func.lower(Project.home_repo), Project.name))
    return dict(rows.all())


@router.get("/github/repositories")
async def reachable_repositories(request: Request, session: Session) -> ReachableRepositories:
    """List the repositories the GitHub App can reach and the person admins, to pick a new project's home from."""
    try:
        app = github_app.shared_app(request.app.state.settings)
        info = await app.app_info()
        names = await app.reachable_repositories()
    except GitHubAppConfigError as exc:
        return ReachableRepositories(error=f"the GitHub App is not configured: {exc}")
    except (GitHubError, httpx.HTTPError) as exc:
        return ReachableRepositories(error=f"cannot list the App's repositories: {exc}")
    names = await admin_homes(session, app, request.state.viewer, names)
    homes = await _projects_by_home(session)
    return ReachableRepositories(
        app_slug=info.slug,
        install_url=install_url(info.slug),
        repositories=[ReachableRepository(full_name=n, project=homes.get(n.lower())) for n in names],
    )


@router.get("/github/repositories/{owner}/{name}/config")
async def repository_config(owner: Name, name: Name, request: Request, session: Session) -> RepositoryConfig:
    """Say whether the repository's default branch has `.fact/project.yaml`; 422 when the App cannot read it."""
    full_name = f"{owner}/{name}"
    settings = request.app.state.settings
    try:
        app = github_app.shared_app(settings)
        if not await admin_homes(session, app, request.state.viewer, [full_name]):  # as the list leaves it out
            detail = f"Registering a project needs admin on {full_name} on GitHub, confirmed now"
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)
        found = await has_project_file(settings, full_name, app)
    except GitHubAppConfigError as exc:
        detail = f"the GitHub App is not configured: {exc}"
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail) from exc
    except HomeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return RepositoryConfig(full_name=full_name, has_config=found)
