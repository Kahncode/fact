"""
The project registry over HTTP: list, read (with the project-wide settings of its `.fact/project.yaml` and the load of its runner pool), delete, pause.

`GET /projects` lists the viewer's own projects (`listed`: any role, a factory admin's too; every one for the service);
any other project a viewer may read still opens by link. Each project says its `status`: `onboarding` (a name and a home, whose settings are not read) or `active`. Creating
one is New project's onboarding (`fact.api.routers.project_onboarding`).

`DELETE /projects/{project}`, the name repeated in the body as a guard, deletes the project and everything fact holds
of it (`fact.api.project_delete`); nothing on GitHub changes. It refuses (409) the factory project and a project with
an open run (`open_runs`), which the person pauses and waits for.

`POST /projects/{project}/pause` stops the scheduler from starting the project's tasks (runs already going continue, and
Run now still starts one); `resume` lets it start them again, at once. Each project says whether its new runs are
held and why (`held`: paused); each also keeps its project's Inbox item (`project_paused`) after the response.

`POST /projects/{project}/budget/lift` (an admin's Lift for today) lifts the hold of a project that spent its daily
budget for the rest of the UTC day (`projects.budget_lifted_at`, `fact.api.budgets`): its held runs and tasks go on.

`GET /projects/{project}/problems` lists what stops or weakens the whole project, most severe first
(`fact.api.project_problems`): the UI's one banner shows the first, and each is an item of its Inbox.
"""

from typing import Annotated

from fact.api import audit
from fact.api.auth import USER
from fact.api.auth.access import Viewer, access_of, listed_ids
from fact.api.auth.policy import listed, project
from fact.api.auth.resolvers import by_project
from fact.api.budgets import now, spends
from fact.api.config_lines import section_lines
from fact.api.config_pushes import pushes_of
from fact.api.deps import get_session
from fact.api.pools import project_pool_load
from fact.api.project_delete import ProjectBusyError, delete_rows, delete_schedules, forget_files, open_runs, publish
from fact.api.project_home import HomeError, project_settings_text
from fact.api.project_problem_inbox import keep_soon
from fact.api.project_problem_state import project_problems
from fact.api.project_problems import ProjectProblem
from fact.api.projects import is_onboarding, ref_of
from fact.api.scheduler import start_project_pool
from fact.api.schemas import ProjectDetail, ProjectOut, RepositoryOut, RunsHeld
from fact.api.temporal_namespaces import delete_namespace
from fact.core.budget import DaySpend
from fact.core.db import byte_order
from fact.core.models import Project, Repository
from fact.core.project_config import project_pool
from fact.core.settings import Settings, project_path
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


def _held(project: Project) -> list[RunsHeld]:
    """Why the scheduler starts none of the project's tasks now: paused."""
    return [RunsHeld(reason="paused", detail=f"project {project.name} is paused")] if project.paused else []


async def project_out(session: AsyncSession, project: Project, viewer: Viewer, settings: Settings) -> ProjectOut:
    """Return the project as its routes answer it, with what `viewer` may do to it (`access`)."""
    query = select(Repository).where(Repository.project_id == project.id)
    repos = await session.scalars(query.order_by(Repository.merge_order, Repository.full_name))
    path = project_path(ref_of(project))
    return ProjectOut(
        id=project.id,
        name=project.name,
        home_repo=project.home_repo,
        path=path.as_posix() if path else None,
        repositories=[RepositoryOut.model_validate(r) for r in repos],
        status=project.status,
        paused=project.paused,
        visibility=project.visibility,
        access=access_of(viewer, project),
        held=_held(project),
        open_runs=await open_runs(session, project.id),
        config_pushes=pushes_of(settings, project),
        first_sync_requested=project.first_sync_requested_at is not None,
    )


async def find_project(session: AsyncSession, name: str) -> Project:
    project = await session.scalar(select(Project).where(Project.name == name))
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {name}")
    return project


@router.get("/projects", dependencies=[listed()])
async def list_projects(request: Request, session: Session) -> list[ProjectOut]:
    query = select(Project).order_by(byte_order(Project.name))
    if (ids := listed_ids(request.state.viewer)) is not None:
        query = query.where(Project.id.in_(ids))
    projects = await session.scalars(query)
    return [await project_out(session, p, request.state.viewer, request.app.state.settings) for p in projects]


@router.get("/projects/{project}", dependencies=[project("read", by_project(), anonymous=True)])
async def get_project(project: str, request: Request, session: Session) -> ProjectDetail:
    row = await find_project(session, project)
    out = await project_out(session, row, request.state.viewer, request.app.state.settings)
    if is_onboarding(row):  # a name and a home: nothing of its `.fact/` is read
        return ProjectDetail(**out.model_dump())
    try:
        config, text = await project_settings_text(request.app.state.settings, ref_of(row))
    except HomeError as exc:
        return ProjectDetail(**out.model_dump(), settings_error=str(exc))
    pool = await project_pool_load(request.app.state.settings, session, project_pool(row.name, config).name)
    spend = (await spends(session, {row.name: config.budget_usd_per_day})).get(row.name)
    lines = section_lines(text)
    return ProjectDetail(
        **out.model_dump(), settings=config.model_dump(mode="json"), settings_lines=lines, pool=pool, spend=spend
    )


@router.get("/projects/{project}/problems", dependencies=[project("read", by_project(), anonymous=True)])
async def get_project_problems(project: str, request: Request, session: Session) -> list[ProjectProblem]:
    """List what stops or weakens the project now, ordered: errors, warnings, info, then the cases' order."""
    row = await find_project(session, project)
    return await project_problems(request.app.state.settings, session, row)


class ProjectDeletion(BaseModel):
    name: str  # the project's name again, as the person typed it: a guard against deleting the wrong one


@router.delete(
    "/projects/{project}", dependencies=[project("admin", by_project())], status_code=status.HTTP_204_NO_CONTENT
)
async def delete_project(
    project: str, body: ProjectDeletion, request: Request, session: Session, background: BackgroundTasks
) -> None:
    """Delete the project and everything fact holds of it at once; its files and Schedules go after, best effort."""
    if body.name != project:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"The name typed is not {project}")
    row = await session.scalar(select(Project).where(Project.name == project).with_for_update())
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {project}")
    actor = await audit.actor_of(session, request.state.viewer, row)  # before its roles go with it
    try:
        deleted = await delete_rows(session, row)
        await audit.record(session, actor, "project.delete", project)
        await session.commit()
    except ProjectBusyError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except IntegrityError as exc:  # a run started meanwhile, on a database that did not lock the row
        raise HTTPException(status.HTTP_409_CONFLICT, f"Project {project} has an open run") from exc
    state = request.app.state
    publish(state.broker, deleted)
    background.add_task(forget_files, state.artifacts, state.settings, deleted.runs)
    background.add_task(delete_schedules, state.temporal, state.sessions, project)
    background.add_task(delete_namespace, state.temporal, state.settings, project)


@router.post("/projects/{project}/pause", dependencies=[project("admin", by_project())])
async def pause_project(project: str, request: Request, session: Session, background: BackgroundTasks) -> ProjectOut:
    """Start none of the project's tasks by the scheduler; runs already going continue, and Run now still starts."""
    row = await find_project(session, project)
    row.paused = True
    await audit.record(session, request, "project.pause", project, project=row)
    await session.commit()
    state = request.app.state
    background.add_task(keep_soon, state.settings, state.sessions, [project])
    return await project_out(session, row, request.state.viewer, request.app.state.settings)


@router.post("/projects/{project}/resume", dependencies=[project("admin", by_project())])
async def resume_project(project: str, request: Request, session: Session, background: BackgroundTasks) -> ProjectOut:
    """Let the scheduler start the project's tasks again, filling its pool's free slots after the response."""
    row = await find_project(session, project)
    row.paused = False
    await audit.record(session, request, "project.resume", project, project=row)
    await session.commit()
    background.add_task(start_project_pool, request.app.state, project)
    background.add_task(keep_soon, request.app.state.settings, request.app.state.sessions, [project])
    return await project_out(session, row, request.state.viewer, request.app.state.settings)


@router.post("/projects/{project}/budget/lift", dependencies=[project("admin", by_project())])
async def lift_budget(project: str, request: Request, session: Session, background: BackgroundTasks) -> DaySpend | None:
    """Lift the daily budget's hold for the rest of the UTC day: its held runs and tasks go on, after the response."""
    row = await find_project(session, project)
    row.budget_lifted_at = now()
    await audit.record(session, request, "project.budget_lift", project, project=row)
    await session.commit()
    state = request.app.state
    background.add_task(start_project_pool, state, project)
    background.add_task(keep_soon, state.settings, state.sessions, [project])
    try:
        config, _ = await project_settings_text(state.settings, ref_of(row))
    except HomeError:
        return None
    return (await spends(session, {project: config.budget_usd_per_day})).get(project)
