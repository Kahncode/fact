"""
A project's Settings page beyond its project-wide settings: its workflow files, its GitHub access, its labels.

`GET /projects/{project}/workflows` reads each `.fact/workflows/<name>.yaml` (from the local checkout, else GitHub), as
`GET /projects/{project}` reads `.fact/project.yaml`: a file that cannot be read is said in `error`, not as an HTTP error.
Each workflow also carries its `ChangeSet` steps' merge and classify settings, read from its code's declarations
(`fact.api.workflow_steps`); code that cannot be read leaves them out. A workflow its code declares with no file beside
it is listed too, with its code's path and no stages.
`POST /projects/{project}/github/check` mints an installation token for each of the project's repositories and says
what the App reached (never the token); `POST /projects/{project}/labels/sync` creates fact's labels on its task
repository and fixes the color and description of existing ones, never deleting a label.
"""

from datetime import datetime
from typing import Annotated

import httpx
from fact.api.auth import USER
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_project
from fact.api.config_lines import whole_file
from fact.api.deps import get_session
from fact.api.project_home import HomeError, parse_workflows, project_settings, workflow_files
from fact.api.projects import ref_of
from fact.api.schemas import LineRange
from fact.api.workflow_steps import SOURCE_SUFFIX, ChangeSetSettings, workflow_change_sets
from fact.core.github import GitHubAppConfigError, GitHubError, LabelAction, sync_labels
from fact.core.github import app as github_app
from fact.core.models import Project, Repository
from fact.core.project_config import FACT_DIR
from fact.core.workflow_config import WORKFLOW_SUFFIX, WORKFLOWS_DIR, WorkflowConfig
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


class WorkflowStageOut(BaseModel):
    stage: str  # a stage id, or `*` for every stage
    harness: str | None = None
    model: str | None = None
    prompt: str | None = None  # `.fact/prompts/<prompt>.md`
    max_fixes: int | None = None


class WorkflowOut(BaseModel):
    name: str
    # the file in the home repository, such as `.fact/workflows/standard.yaml`; its code (`standard.py`) when it has none
    path: str
    types: list[str]  # the task types it serves; empty: any
    complexities: list[str]  # the complexities it serves; empty: any
    stages: list[WorkflowStageOut]  # as the file orders them
    # its `ChangeSet` steps as its code declares them: how each merges and classifies
    change_sets: list[ChangeSetSettings] = []
    lines: LineRange | None = None  # the whole file's lines, for a link to it on GitHub; None when unreadable


class ProjectWorkflows(BaseModel):
    workflows: list[WorkflowOut] = []
    error: str | None = None  # the files cannot be read: why


class RepositoryAccess(BaseModel):
    full_name: str
    ok: bool
    installation_id: int | None = None
    account: str | None = None  # the account the App is installed on
    expires_at: datetime | None = None  # of the token minted for the check
    error: str | None = None


class GitHubAccess(BaseModel):
    app_slug: str | None = None
    app_id: int | None = None
    repositories: list[RepositoryAccess] = []
    error: str | None = None  # the App itself cannot be used (not configured, GitHub unreachable)


class LabelOut(BaseModel):
    name: str
    action: LabelAction


class LabelSync(BaseModel):
    repo: str
    labels: list[LabelOut]
    changed: int


async def _project(session: AsyncSession, name: str) -> Project:
    project = await session.scalar(select(Project).where(Project.name == name))
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {name}")
    return project


def _workflow_out(name: str, config: WorkflowConfig) -> WorkflowOut:
    stages = [WorkflowStageOut(stage=stage, **s.model_dump()) for stage, s in config.stages.items()]
    return WorkflowOut(
        name=name,
        path=f"{FACT_DIR}/{WORKFLOWS_DIR}/{name}{WORKFLOW_SUFFIX}",
        types=list(config.serves.types),
        complexities=list(config.serves.complexities),
        stages=stages,
    )


@router.get("/projects/{project}/workflows", dependencies=[project("read", by_project())])
async def get_project_workflows(project: str, request: Request, session: Session) -> ProjectWorkflows:
    row = await _project(session, project)
    try:
        files = await workflow_files(request.app.state.settings, ref_of(row))
        configs = parse_workflows(files)
    except HomeError as exc:
        return ProjectWorkflows(error=str(exc))
    code = workflow_change_sets(files.sources)
    workflows = [
        _workflow_out(n, c).model_copy(
            update={"lines": whole_file(files.configs[n]), "change_sets": code[n].change_sets if n in code else []}
        )
        for n, c in configs.items()
    ]
    # a workflow with no file beside its code is valid (docs/spec/09): listed from its code, with the defaults' serves
    workflows += [
        WorkflowOut(
            name=n,
            path=f"{FACT_DIR}/{WORKFLOWS_DIR}/{c.file}{SOURCE_SUFFIX}",
            types=[],
            complexities=[],
            stages=[],
            change_sets=c.change_sets,
        )
        for n, c in sorted(code.items())
        if n not in configs
    ]
    return ProjectWorkflows(workflows=workflows)


async def _repository_access(app: github_app.GitHubApp, full_name: str) -> RepositoryAccess:
    try:
        token = await app.installation_token(full_name)
    except (GitHubError, httpx.HTTPError) as exc:
        return RepositoryAccess(full_name=full_name, ok=False, error=str(exc) or type(exc).__name__)
    return RepositoryAccess(
        full_name=full_name,
        ok=True,
        installation_id=token.installation.id,
        account=token.installation.account,
        expires_at=token.expires_at,
    )


@router.post("/projects/{project}/github/check", dependencies=[project("write", by_project())])
async def check_github_access(project: str, request: Request, session: Session) -> GitHubAccess:
    """Mint a token for the home and each repository of the project; say what the App reached (never the token)."""
    row = await _project(session, project)
    repos = await session.scalars(select(Repository.full_name).where(Repository.project_id == row.id))
    names = list(dict.fromkeys([row.home_repo, *repos]))
    app = github_app.shared_app(request.app.state.settings)
    try:
        info = await app.app_info()
    except GitHubAppConfigError as exc:
        return GitHubAccess(error=f"the GitHub App is not configured: {exc}")
    except (GitHubError, httpx.HTTPError) as exc:
        return GitHubAccess(error=f"cannot reach GitHub: {exc}")
    return GitHubAccess(
        app_slug=info.slug, app_id=info.id, repositories=[await _repository_access(app, n) for n in names]
    )


@router.post("/projects/{project}/labels/sync", dependencies=[project("write", by_project())])
async def sync_project_labels(project: str, request: Request, session: Session) -> LabelSync:
    """Create fact's labels on the project's task repository (409 when its tasks are not GitHub issues)."""
    row = await _project(session, project)
    settings = request.app.state.settings
    try:
        config = await project_settings(settings, ref_of(row))
    except HomeError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    if config.task_source is None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{project} names no task source: it has no GitHub issues")
    repo = config.task_source.repo
    app = github_app.shared_app(settings)
    try:
        token = await app.installation_token(repo)
        async with app.api_client(token.token) as client:
            changes = await sync_labels(client, repo)
    except (GitHubError, httpx.HTTPError) as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"cannot sync the labels of {repo}: {exc}") from exc
    labels = [LabelOut(name=c.name, action=c.action) for c in changes]
    return LabelSync(repo=repo, labels=labels, changed=sum(c.action is not LabelAction.UNCHANGED for c in changes))
