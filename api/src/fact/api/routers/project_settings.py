"""
A project's Settings page beyond its project-wide settings: its workflow files, its GitHub access, its labels.

`GET /projects/{project}/workflows` reads each `.fact/workflows/<name>.yaml` (from the local checkout, else GitHub), as
`GET /projects/{project}` reads `.fact/project.yaml`: a file that cannot be read is said in `error`, not as an HTTP error.
An answer read from GitHub is kept in the process for `WORKFLOWS_TTL` seconds, per project and home, so repeated reads
(anonymous ones on a public project included) cost no GitHub calls; losing it only costs speed.
Each workflow also carries its `ChangeSet` steps' merge settings, read from its code's declarations
(`fact.api.workflow_steps`); code that cannot be read leaves them out. A workflow its code declares with no file beside
it is listed too, with its code's path and no stages. `secrets` names the secrets the workflows' harnesses reference
(`fact.api.harness_secrets`), the lines Connect a runner asks for in the runner's `.env`.
`POST /projects/{project}/github/check` mints an installation token for each of the project's repositories and says
what the App reached (never the token), and on a `github` pool whether it can dispatch the runner workflow
(`fact.api.github_runner_check`); `POST /projects/{project}/labels/sync` creates fact's labels on its task
repository and fixes the color and description of existing ones, never deleting a label.
`PUT /projects/{project}/visibility` makes the project public or private (the Danger zone's Make public): public only
while every repository of the project reads as public on GitHub through the App at that moment, else 409 naming the
private or unreadable ones, and never the internal project; private always. Nothing about the repositories' privacy is
stored, and nothing checks it again later (`16-decisions.md`, Public projects).
"""

import asyncio
import time
from datetime import datetime
from typing import Annotated

import httpx
from fact.api import audit
from fact.api.auth import USER
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_project
from fact.api.config_lines import whole_file
from fact.api.deps import get_session
from fact.api.github_runner_check import GitHubRunnerCheck, runner_check
from fact.api.harness_secrets import referenced_secrets
from fact.api.organizations import is_internal
from fact.api.project_home import HomeError, parse_workflows, project_settings, workflow_files
from fact.api.projects import ref_of
from fact.api.routers.projects import project_out
from fact.api.schemas import LineRange, ProjectOut
from fact.api.workflow_steps import SOURCE_SUFFIX, ChangeSetSettings, workflow_change_sets
from fact.core.enums import ProjectVisibility
from fact.core.github import GitHubAppConfigError, GitHubError, LabelAction, sync_labels
from fact.core.github import app as github_app
from fact.core.models import Project, Repository
from fact.core.project_config import FACT_DIR
from fact.core.settings import Settings, project_path
from fact.core.workflow_config import WORKFLOW_SUFFIX, WORKFLOWS_DIR, WorkflowConfig
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]

WORKFLOWS_TTL = 180.0  # seconds a workflows answer read from a project's home on GitHub is reused


class WorkflowStageOut(BaseModel):
    stage: str  # a stage id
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
    secrets: list[str] = []  # the secret names their harnesses reference, never a value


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
    runner: GitHubRunnerCheck | None = None  # on a `github` pool: whether the App can dispatch its runner workflow


class LabelOut(BaseModel):
    name: str
    action: LabelAction


class LabelSync(BaseModel):
    repo: str
    labels: list[LabelOut]
    changed: int


class VisibilityChange(BaseModel):
    visibility: ProjectVisibility


async def _repositories(session: AsyncSession, project: Project) -> list[str]:
    """Return the project's home and each of its repositories, the home first, each once."""
    repos = await session.scalars(select(Repository.full_name).where(Repository.project_id == project.id))
    return list(dict.fromkeys([project.home_repo, *repos]))


async def _public(app: github_app.GitHubApp, full_name: str) -> bool:
    """Whether the App reads `full_name` as public now; a repository it cannot read is not."""
    try:
        return await app.is_public(full_name)
    except GitHubError, httpx.HTTPError:
        return False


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


@router.get("/projects/{project}/workflows", dependencies=[project("read", by_project(), anonymous=True)])
async def get_project_workflows(project: str, request: Request, session: Session) -> ProjectWorkflows:
    """List the project's workflows; read from GitHub at most once per `WORKFLOWS_TTL` (a checkout each time)."""
    row = await _project(session, project)
    settings: Settings = request.app.state.settings
    ref = ref_of(row)
    if project_path(ref) is not None:
        return await _read_workflows(settings, row)
    key, now = (ref.name, ref.home), time.monotonic()
    cached = _workflows_read.get(key)
    if cached is not None and now - cached[0] < WORKFLOWS_TTL:
        return cached[1]
    answer = await _read_workflows(settings, row)
    _workflows_read[key] = (now, answer)
    return answer


_workflows_read: dict[tuple[str, str], tuple[float, ProjectWorkflows]] = {}  # (project, home): (read at, answer)


def forget_workflows() -> None:
    """Drop the cached workflows answers (each test starts from none)."""
    _workflows_read.clear()


async def _read_workflows(settings: Settings, row: Project) -> ProjectWorkflows:
    try:
        files = await workflow_files(settings, ref_of(row))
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
    return ProjectWorkflows(workflows=workflows, secrets=referenced_secrets(files.sources))


@router.put("/projects/{project}/visibility", dependencies=[project("admin", by_project())])
async def set_project_visibility(
    project: str, body: VisibilityChange, request: Request, session: Session
) -> ProjectOut:
    """Make the project public (409 while any repository is not public on GitHub now, or it is internal) or private."""
    row = await _project(session, project)
    if body.visibility is ProjectVisibility.PUBLIC:
        if is_internal(row):
            raise HTTPException(status.HTTP_409_CONFLICT, f"{project} is the factory's own project: it is never public")
        names = await _repositories(session, row)
        try:
            app = github_app.shared_app(request.app.state.settings)
        except GitHubAppConfigError as exc:
            detail = f"{project} cannot be public: the GitHub App is not configured ({exc}), so it reads none of: "
            raise HTTPException(status.HTTP_409_CONFLICT, detail + ", ".join(names)) from exc
        public = await asyncio.gather(*(_public(app, n) for n in names))
        if not_public := [n for n, ok in zip(names, public, strict=True) if not ok]:
            detail = (
                f"{project} cannot be public: not public on GitHub or not readable by the App: {', '.join(not_public)}"
            )
            raise HTTPException(status.HTTP_409_CONFLICT, detail)
    row.visibility = body.visibility
    await audit.record(session, request, "project.visibility", project, project=row, detail={"to": body.visibility})
    await session.commit()
    return await project_out(session, row, request.state.viewer)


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


@router.post("/projects/{project}/github/check", dependencies=[project("admin", by_project())])
async def check_github_access(project: str, request: Request, session: Session) -> GitHubAccess:
    """
    Mint a token for the home and each repository of the project; say what the App reached (never the token).

    On a `github` pool, also whether the App can dispatch the runner workflow (`runner`).
    """
    row = await _project(session, project)
    names = await _repositories(session, row)
    app = github_app.shared_app(request.app.state.settings)
    try:
        info = await app.app_info()
    except GitHubAppConfigError as exc:
        return GitHubAccess(error=f"the GitHub App is not configured: {exc}")
    except (GitHubError, httpx.HTTPError) as exc:
        return GitHubAccess(error=f"cannot reach GitHub: {exc}")
    return GitHubAccess(
        app_slug=info.slug,
        app_id=info.id,
        repositories=[await _repository_access(app, n) for n in names],
        runner=await runner_check(request.app.state.settings, session, row, app),
    )


@router.post("/projects/{project}/labels/sync", dependencies=[project("admin", by_project())])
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
    await audit.record(session, request, "project.labels_sync", repo, project=row)
    await session.commit()
    return LabelSync(repo=repo, labels=labels, changed=sum(c.action is not LabelAction.UNCHANGED for c in changes))
