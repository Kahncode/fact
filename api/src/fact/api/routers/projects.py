"""
The project registry over HTTP: list, read (with the project-wide settings of its `.fact/project.yaml`), create.

Creating a project checks its home first (`fact.api.project_home`): the GitHub App reaches it and its
`.fact/project.yaml` exists and parses; otherwise nothing is registered and the answer (422) says what is wrong.
"""

from pathlib import Path
from typing import Annotated

from fact.api.deps import get_session
from fact.api.project_home import HomeError, project_settings, read_home_config
from fact.api.projects import ref_of, set_repositories
from fact.api.schemas import ProjectDetail, ProjectOut, RepositoryOut
from fact.core.github import split_full_name
from fact.core.models import Project, Repository
from fact.core.settings import Settings, project_path
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

PROJECT_NAME = r"^[A-Za-z0-9][A-Za-z0-9._-]*$"  # it names a Temporal queue (`wf-<name>`) and a folder


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200, pattern=PROJECT_NAME)
    home: str = Field(max_length=300)  # GitHub "owner/repo" holding the project's `.fact/`
    path: str | None = Field(default=None, max_length=1000)  # an absolute path to a local checkout of the home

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
    )


@router.get("/projects")
async def list_projects(session: Annotated[AsyncSession, Depends(get_session)]) -> list[ProjectOut]:
    return [await _out(session, p) for p in await session.scalars(select(Project).order_by(Project.name))]


@router.get("/projects/{name}")
async def get_project(
    name: str, request: Request, session: Annotated[AsyncSession, Depends(get_session)]
) -> ProjectDetail:
    project = await session.scalar(select(Project).where(Project.name == name))
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {name}")
    out = await _out(session, project)
    try:
        config = await project_settings(request.app.state.settings, ref_of(project))
    except HomeError as exc:
        return ProjectDetail(**out.model_dump(), settings_error=str(exc))
    return ProjectDetail(**out.model_dump(), settings=config.model_dump(mode="json"))


@router.post("/projects", status_code=status.HTTP_201_CREATED)
async def create_project(
    body: ProjectCreate, request: Request, session: Annotated[AsyncSession, Depends(get_session)]
) -> ProjectDetail:
    if await session.scalar(select(Project).where(Project.name == body.name)) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Project {body.name} exists already")
    settings: Settings = request.app.state.settings
    try:
        config = await read_home_config(settings, body.home)
    except HomeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    project = Project(name=body.name, home_repo=body.home, path=body.path)
    session.add(project)
    await session.flush()
    await set_repositories(session, project, config.repositories)
    try:
        await session.commit()
    except IntegrityError as exc:  # created meanwhile by another request
        raise HTTPException(status.HTTP_409_CONFLICT, f"Project {body.name} exists already") from exc
    out = await _out(session, project)
    return ProjectDetail(**out.model_dump(), settings=config.model_dump(mode="json"))
