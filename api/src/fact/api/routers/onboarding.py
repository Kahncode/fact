"""
New project onboarding: the repositories the GitHub App reaches, and the check of a home before registering it.

`GET /github/repositories` lists every repository the App's installations reach, each with the project whose home it
is, if one is registered. `POST /projects/check` reads a home's `.fact/project.yaml` as `POST /projects` would and
says what is missing, apart: the App's access (`access_error`) or the file itself (`config_error`). Registering is
`POST /projects` (`fact.api.routers.projects`).
"""

from typing import Annotated

import httpx
from fact.api.auth import USER
from fact.api.deps import get_session
from fact.api.project_home import HomeAccessError, HomeConfigError, read_home_config
from fact.core.github import GitHubAppConfigError, GitHubError, split_full_name
from fact.core.github import app as github_app
from fact.core.models import Project
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


class ReachableRepository(BaseModel):
    full_name: str
    project: str | None = None  # the registered project whose home it is


class ReachableRepositories(BaseModel):
    app_slug: str | None = None
    install_url: str | None = None  # where to install the App on more repositories
    repositories: list[ReachableRepository] = []
    error: str | None = None  # the App itself cannot be used (not configured, GitHub unreachable)


class HomeCheckIn(BaseModel):
    home: str = Field(max_length=300)  # GitHub "owner/repo"

    @field_validator("home")
    @classmethod
    def _full_name(cls, value: str) -> str:
        split_full_name(value)
        return value


class HomeCheck(BaseModel):
    """Whether the home can be registered: `ok` when the App reaches it and its `.fact/project.yaml` parses."""

    home: str
    ok: bool
    access_error: str | None = None  # the App cannot read the home
    config_error: str | None = None  # the App reads it, but `.fact/project.yaml` is missing or invalid
    name: str | None = None  # the `name` its `.fact/project.yaml` gives, the default to register it under
    repositories: list[str] = []  # the repositories its `.fact/project.yaml` lists
    project: str | None = None  # the project registered with this home already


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


@router.post("/projects/check")
async def check_home(body: HomeCheckIn, request: Request, session: Session) -> HomeCheck:
    """Check a home as registering it would, registering nothing; what is wrong is in the answer, not an HTTP error."""
    project = (await _projects_by_home(session)).get(body.home.lower())
    try:
        config = await read_home_config(request.app.state.settings, body.home)
    except HomeAccessError as exc:
        return HomeCheck(home=body.home, ok=False, access_error=str(exc), project=project)
    except HomeConfigError as exc:
        return HomeCheck(home=body.home, ok=False, config_error=str(exc), project=project)
    repositories = [r.full_name for r in config.repositories]
    return HomeCheck(home=body.home, ok=True, name=config.name, repositories=repositories, project=project)
