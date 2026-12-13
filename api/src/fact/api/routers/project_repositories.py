"""
A config version's repositories, recorded for the project (`fact.api.repository_confirmations`).

`PUT /projects/{project}/repositories` (`service`: the control worker calls it for each new config version it loads)
records every repository the version's `.fact/project.yaml` lists, and the repository base it names (`base`, null for
none; left as it was when the body omits it), whose pushes GitHub's webhook then records (`fact.api.config_pushes`). It checks nothing on GitHub: a repository it adds
waits for an admin of it to confirm it in the project's Settings, and no run gets a token for it until then; one
already recorded keeps its confirmation.
"""

from typing import Annotated

from fact.api.auth import SERVICE
from fact.api.auth.policy import service
from fact.api.config_pushes import ReportedBase, report_base
from fact.api.deps import get_session
from fact.api.projects import set_repositories
from fact.api.routers.projects import find_project
from fact.core.models import Project
from fact.core.project_config import RepositoryConfig
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[SERVICE, service()])

Session = Annotated[AsyncSession, Depends(get_session)]
MAX_REPOSITORIES = 50


class VersionRepositories(BaseModel):
    repositories: list[RepositoryConfig] = Field(max_length=MAX_REPOSITORIES)  # as the version's project.yaml lists
    base: ReportedBase | None = None  # its repository base (`extends: {repo, ref}`), None without one or for `stock`


async def record_version(session: AsyncSession, project: Project, body: VersionRepositories) -> None:
    """Record a version's repositories, and its repository base when the body names it (or none) at all."""
    await set_repositories(session, project, body.repositories)
    if "base" in body.model_fields_set:
        report_base(project, body.base)


@router.put("/projects/{project}/repositories")
async def record_version_repositories(project: str, body: VersionRepositories, session: Session) -> VersionRepositories:
    """Record a version's repositories; one it adds waits for an admin of it to confirm it."""
    await record_version(session, await find_project(session, project), body)
    await session.commit()
    return body
