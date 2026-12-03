"""
A config version's repositories, checked against the project's admins (`fact.api.repository_admins`).

`PUT /projects/{project}/repositories` (`service`: the control worker calls it for each new config version it loads)
records the repositories the version's `.fact/project.yaml` lists once at least one of the project's admins is `admin`
on each it adds beyond the home and those recorded. 409 refuses the version, naming them (a `project` refusal: the
current version stays); 503 when GitHub cannot say now, so the worker tries the version again next round.
"""

from typing import Annotated

from fact.api.auth import SERVICE
from fact.api.auth.policy import service
from fact.api.deps import get_session
from fact.api.project_access.github import AccessUnresolvedError
from fact.api.projects import set_repositories
from fact.api.repository_admins import UnadministeredError, check_listed
from fact.api.routers.projects import find_project
from fact.core.github import GitHubAppConfigError
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.project_config import RepositoryConfig
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1", dependencies=[SERVICE, service()])

Session = Annotated[AsyncSession, Depends(get_session)]
MAX_REPOSITORIES = 50


class VersionRepositories(BaseModel):
    repositories: list[RepositoryConfig] = Field(max_length=MAX_REPOSITORIES)  # as the version's project.yaml lists


@router.put("/projects/{project}/repositories")
async def record_version_repositories(
    project: str, body: VersionRepositories, request: Request, session: Session
) -> VersionRepositories:
    """Record a version's repositories once the project's admins administer those it adds; 409 refuses it."""
    row = await find_project(session, project)
    try:
        await check_listed(session, github_app.shared_app(request.app.state.settings), row, body.repositories)
    except UnadministeredError as exc:
        log.warning("version_repositories_refused", project=project, repositories=exc.names)
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except (AccessUnresolvedError, GitHubAppConfigError) as exc:
        detail = f"GitHub could not say whether {project}'s admins administer its repositories now: {exc}"
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail) from exc
    await set_repositories(session, row, body.repositories)
    await session.commit()
    return body
