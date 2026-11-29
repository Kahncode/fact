"""
The project registry over HTTP: list, read (with the project-wide settings of its `.fact/project.yaml` and the load of its runner pool), create, pause.

Creating a project checks its home first (`fact.api.project_home`): the GitHub App reaches it and its
`.fact/project.yaml` exists and parses; otherwise nothing is registered and the answer (422) says what is wrong.

`POST /projects/{name}/pause` stops the scheduler from starting the project's tasks (runs already going continue, and
Run now still starts one); `resume` lets it start them again, at once. Each project says whether its new runs are
held and why (`held`: paused, or the usage gate's last answer holding every start until a time), for the Home banners.
"""

from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fact.api.auth import USER
from fact.api.config_lines import config_lines
from fact.api.deps import get_session
from fact.api.pools import project_pool_load
from fact.api.project_home import HomeError, project_settings, read_home_config
from fact.api.projects import ref_of, set_repositories
from fact.api.scheduler import start_project_pool
from fact.api.schemas import ProjectDetail, ProjectOut, RepositoryOut, RunsHeld
from fact.core.github import split_full_name
from fact.core.models import Project, Repository
from fact.core.settings import Settings, project_path
from fact.core.usage_gate import UsageCheck
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]

PROJECT_NAME = r"^[A-Za-z0-9][A-Za-z0-9._-]*$"  # it names a Temporal queue (`wf-<name>`) and a folder


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200, pattern=PROJECT_NAME)
    home: str = Field(max_length=300)  # GitHub "owner/repo" holding the project's `.fact/`
    path: str | None = Field(default=None, max_length=1000)  # an absolute path to a local checkout of the home
    paused: bool = False  # registered paused: the scheduler starts none of its tasks until it is resumed

    @field_validator("home")
    @classmethod
    def _full_name(cls, value: str) -> str:
        split_full_name(value)
        return value

    @field_validator("path")
    @classmethod
    def _absolute_folder(cls, value: str | None) -> str | None:
        if value is None:
            return None
        path = Path(value).expanduser()
        if not path.is_absolute():
            msg = "must be an absolute path"
            raise ValueError(msg)
        if not path.is_dir():
            msg = f"{path} is not a folder"
            raise ValueError(msg)
        return path.as_posix()


def _held(project: Project, usage: UsageCheck | None) -> list[RunsHeld]:
    """Why the scheduler starts none of the project's tasks now: paused, then the usage gate's last answer."""
    held = []
    if project.paused:
        held.append(RunsHeld(reason="paused", detail=f"project {project.name} is paused"))
    if usage is not None and usage.held(datetime.now(UTC)):
        held.append(RunsHeld(reason="usage", until=usage.next_call_at, detail=usage.reason))
    return held


async def _usage(request: Request) -> UsageCheck | None:
    """Return the usage gate's last answer (any process's): it holds every project's starts alike. Never calls."""
    return await request.app.state.scheduler.gate.latest()


async def _out(session: AsyncSession, project: Project, usage: UsageCheck | None) -> ProjectOut:
    query = select(Repository).where(Repository.project_id == project.id)
    repos = await session.scalars(query.order_by(Repository.merge_order, Repository.full_name))
    path = project_path(ref_of(project))
    return ProjectOut(
        id=project.id,
        name=project.name,
        home_repo=project.home_repo,
        path=path.as_posix() if path else None,
        repositories=[RepositoryOut.model_validate(r) for r in repos],
        paused=project.paused,
        held=_held(project, usage),
    )


async def _project(session: AsyncSession, name: str) -> Project:
    project = await session.scalar(select(Project).where(Project.name == name))
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {name}")
    return project


@router.get("/projects")
async def list_projects(request: Request, session: Session) -> list[ProjectOut]:
    usage = await _usage(request)
    return [await _out(session, p, usage) for p in await session.scalars(select(Project).order_by(Project.name))]


@router.get("/projects/{name}")
async def get_project(name: str, request: Request, session: Session) -> ProjectDetail:
    project = await _project(session, name)
    out = await _out(session, project, await _usage(request))
    try:
        config = await project_settings(request.app.state.settings, ref_of(project))
    except HomeError as exc:
        return ProjectDetail(**out.model_dump(), settings_error=str(exc))
    lines, _ = await config_lines(request.app.state.settings, ref_of(project))
    pool = await project_pool_load(request.app.state.settings, session, config.runner_pool)
    return ProjectDetail(**out.model_dump(), settings=config.model_dump(mode="json"), settings_lines=lines, pool=pool)


@router.post("/projects", status_code=status.HTTP_201_CREATED)
async def create_project(body: ProjectCreate, request: Request, session: Session) -> ProjectDetail:
    if await session.scalar(select(Project).where(Project.name == body.name)) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Project {body.name} exists already")
    settings: Settings = request.app.state.settings
    try:
        config = await read_home_config(settings, body.home)
    except HomeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    project = Project(name=body.name, home_repo=body.home, path=body.path, paused=body.paused)
    session.add(project)
    await session.flush()
    await set_repositories(session, project, config.repositories)
    try:
        await session.commit()
    except IntegrityError as exc:  # created meanwhile by another request
        raise HTTPException(status.HTTP_409_CONFLICT, f"Project {body.name} exists already") from exc
    out = await _out(session, project, await _usage(request))
    return ProjectDetail(**out.model_dump(), settings=config.model_dump(mode="json"))


@router.post("/projects/{name}/pause")
async def pause_project(name: str, request: Request, session: Session) -> ProjectOut:
    """Start none of the project's tasks by the scheduler; runs already going continue, and Run now still starts."""
    project = await _project(session, name)
    project.paused = True
    await session.commit()
    return await _out(session, project, await _usage(request))


@router.post("/projects/{name}/resume")
async def resume_project(name: str, request: Request, session: Session, background: BackgroundTasks) -> ProjectOut:
    """Let the scheduler start the project's tasks again, filling its pool's free slots after the response."""
    project = await _project(session, name)
    project.paused = False
    await session.commit()
    background.add_task(start_project_pool, request.app.state, name)
    return await _out(session, project, await _usage(request))
