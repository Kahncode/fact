"""
The project registry over HTTP: list, read (with the project-wide settings of its `.fact/project.yaml` and the load of its runner pool), create, pause.

The factory project (`factory`) is registered by the API at start; `POST /projects` refuses that name (409).

Creating a project checks its home first (`fact.api.project_home`): the GitHub App reaches it and its
`.fact/project.yaml` exists and parses; otherwise nothing is registered and the answer (422) says what is wrong.

`DELETE /projects/{project}`, the name repeated in the body as a guard, deletes the project and everything fact holds
of it (`fact.api.project_delete`); nothing on GitHub changes. It refuses (409) the factory project and a project with
an open run (`open_runs`), which the person pauses and waits for.

`POST /projects/{project}/pause` stops the scheduler from starting the project's tasks (runs already going continue, and
Run now still starts one); `resume` lets it start them again, at once. Each project says whether its new runs are
held and why (`held`: paused), for the Home banners.
"""

from pathlib import Path
from typing import Annotated

from fact.api.auth import USER
from fact.api.config_lines import section_lines
from fact.api.deps import get_session
from fact.api.pools import project_pool_load
from fact.api.project_delete import ProjectBusyError, delete_rows, delete_schedules, forget_files, open_runs, publish
from fact.api.project_home import HomeError, project_settings_text, read_home_config
from fact.api.projects import ref_of, set_repositories
from fact.api.scheduler import start_project_pool
from fact.api.schemas import ProjectDetail, ProjectOut, RepositoryOut, RunsHeld
from fact.core.factory_project import is_factory
from fact.core.github import split_full_name
from fact.core.models import Project, Repository
from fact.core.settings import Settings, project_path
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


def _held(project: Project) -> list[RunsHeld]:
    """Why the scheduler starts none of the project's tasks now: paused."""
    return [RunsHeld(reason="paused", detail=f"project {project.name} is paused")] if project.paused else []


async def _out(session: AsyncSession, project: Project) -> ProjectOut:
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
        held=_held(project),
        open_runs=await open_runs(session, project.id),
    )


async def _project(session: AsyncSession, name: str) -> Project:
    project = await session.scalar(select(Project).where(Project.name == name))
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {name}")
    return project


@router.get("/projects")
async def list_projects(session: Session) -> list[ProjectOut]:
    return [await _out(session, p) for p in await session.scalars(select(Project).order_by(Project.name))]


@router.get("/projects/{project}")
async def get_project(project: str, request: Request, session: Session) -> ProjectDetail:
    row = await _project(session, project)
    out = await _out(session, row)
    try:
        config, text = await project_settings_text(request.app.state.settings, ref_of(row))
    except HomeError as exc:
        return ProjectDetail(**out.model_dump(), settings_error=str(exc))
    pool = await project_pool_load(request.app.state.settings, session, config.runner_pool)
    return ProjectDetail(
        **out.model_dump(), settings=config.model_dump(mode="json"), settings_lines=section_lines(text), pool=pool
    )


@router.post("/projects", status_code=status.HTTP_201_CREATED)
async def create_project(body: ProjectCreate, request: Request, session: Session) -> ProjectDetail:
    if is_factory(body.name):
        raise HTTPException(status.HTTP_409_CONFLICT, f"{body.name} is the factory project's name, reserved")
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
    out = await _out(session, project)
    return ProjectDetail(**out.model_dump(), settings=config.model_dump(mode="json"))


class ProjectDeletion(BaseModel):
    name: str  # the project's name again, as the person typed it: a guard against deleting the wrong one


@router.delete("/projects/{project}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(
    project: str, body: ProjectDeletion, request: Request, session: Session, background: BackgroundTasks
) -> None:
    """Delete the project and everything fact holds of it at once; its files and Schedules go after, best effort."""
    if body.name != project:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"The name typed is not {project}")
    row = await session.scalar(select(Project).where(Project.name == project).with_for_update())
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {project}")
    try:
        deleted = await delete_rows(session, row)
        await session.commit()
    except ProjectBusyError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except IntegrityError as exc:  # a run started meanwhile, on a database that did not lock the row
        raise HTTPException(status.HTTP_409_CONFLICT, f"Project {project} has an open run") from exc
    state = request.app.state
    publish(state.broker, deleted)
    background.add_task(forget_files, state.artifacts, state.settings, deleted.runs)
    background.add_task(delete_schedules, state.temporal, state.sessions, project)


@router.post("/projects/{project}/pause")
async def pause_project(project: str, session: Session) -> ProjectOut:
    """Start none of the project's tasks by the scheduler; runs already going continue, and Run now still starts."""
    row = await _project(session, project)
    row.paused = True
    await session.commit()
    return await _out(session, row)


@router.post("/projects/{project}/resume")
async def resume_project(project: str, request: Request, session: Session, background: BackgroundTasks) -> ProjectOut:
    """Let the scheduler start the project's tasks again, filling its pool's free slots after the response."""
    row = await _project(session, project)
    row.paused = False
    await session.commit()
    background.add_task(start_project_pool, request.app.state, project)
    return await _out(session, row)
