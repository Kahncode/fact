"""
A config version's repositories, recorded for the project (`fact.api.repository_confirmations`).

`PUT /projects/{project}/repositories` (`service`: the control worker calls it for each new config version it loads)
records every repository the version's `.fact/project.yaml` lists. It checks nothing on GitHub: a repository it adds
waits for an admin of it to confirm it in the project's Settings, and no run gets a token for it until then; one
already recorded keeps its confirmation.
"""

from typing import Annotated

from fact.api.auth import SERVICE
from fact.api.auth.policy import service
from fact.api.deps import get_session
from fact.api.projects import set_repositories
from fact.api.routers.projects import find_project
from fact.core.project_config import RepositoryConfig
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[SERVICE, service()])

Session = Annotated[AsyncSession, Depends(get_session)]
MAX_REPOSITORIES = 50


class VersionRepositories(BaseModel):
    repositories: list[RepositoryConfig] = Field(max_length=MAX_REPOSITORIES)  # as the version's project.yaml lists


@router.put("/projects/{project}/repositories")
async def record_version_repositories(project: str, body: VersionRepositories, session: Session) -> VersionRepositories:
    """Record a version's repositories; one it adds waits for an admin of it to confirm it."""
    row = await find_project(session, project)
    await set_repositories(session, row, body.repositories)
    await session.commit()
    return body
