"""
`GET /projects/{project}/repository-setup`: the repository setup checklist (`docs/spec/task-tracker.md`).

For the home and each repository of the project (the home first, then the task repository when it is none of them),
every check of `fact.core.repository_setup`, read with the App's existing permissions. It writes nothing: no setting,
no label (Sync labels is `POST /projects/{project}/labels/sync`). What the App cannot read, the App itself included
when it is not configured, is `unknown`, and the answer is still 200. What the checks expect of GitHub comes from the
project's workflows' `ChangeSet` declarations (`fact.api.workflow_steps`), the step's defaults where they cannot be
read.
"""

from typing import Annotated

from fact.api.auth import USER
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_project
from fact.api.deps import get_session
from fact.api.project_home import HomeError, project_settings
from fact.api.projects import ref_of
from fact.api.workflow_files import workflow_files
from fact.api.workflow_steps import ChangeSetSettings, workflow_change_sets
from fact.core.github import GitHubAppConfigError
from fact.core.github import app as github_app
from fact.core.github.setup_reads import repository_setup
from fact.core.models import Project, Repository
from fact.core.repository_setup_models import MergePolicy, RepositorySetup
from fact.core.settings import Settings
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


class ProjectRepositorySetup(BaseModel):
    repositories: list[RepositorySetup] = []  # the home first


def merge_policy(change_sets: list[ChangeSetSettings]) -> MergePolicy:
    """Return what the workflows' `ChangeSet` steps ask of GitHub; a value set by code the API cannot read is left out."""
    methods = [c.merge_method for c in change_sets if c.merge_method is not None]
    return MergePolicy(merge_methods=list(dict.fromkeys(methods)), auto_merge=any(c.auto_merge for c in change_sets))


async def _policy(settings: Settings, row: Project) -> MergePolicy:
    try:
        files = await workflow_files(settings, ref_of(row))
    except HomeError:
        return MergePolicy()  # `ChangeSet`'s defaults, what fact's stock workflow declares
    code = workflow_change_sets(files.sources)
    return merge_policy([c for workflow in code.values() for c in workflow.change_sets])


async def _task_repository(settings: Settings, row: Project) -> str | None:
    try:
        config = await project_settings(settings, ref_of(row))
    except HomeError:
        return None
    return config.task_source.repo if config.task_source else None


@router.get("/projects/{project}/repository-setup", dependencies=[project("admin", by_project())])
async def get_repository_setup(project: str, request: Request, session: Session) -> ProjectRepositorySetup:
    """Each repository's setup checklist, advice only; reads GitHub, writes nothing."""
    row = await session.scalar(select(Project).where(Project.name == project))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {project}")
    settings = request.app.state.settings
    repos = await session.scalars(select(Repository.full_name).where(Repository.project_id == row.id))
    try:
        app: github_app.GitHubApp | str = github_app.shared_app(settings)
    except GitHubAppConfigError as exc:
        app = f"the GitHub App is not configured: {exc}"
    setups = await repository_setup(
        app,
        list(dict.fromkeys([row.home_repo, *repos])),
        home=row.home_repo,
        task_repository=await _task_repository(settings, row),
        policy=await _policy(settings, row),
    )
    return ProjectRepositorySetup(repositories=setups)
