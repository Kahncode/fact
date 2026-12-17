"""
New project and its setup over HTTP (`docs/spec/onboarding.md`; `fact.api.onboarding`).

`POST /projects` takes a name, a home and New project's choices (`OnboardingChoices`). Once the person is `admin` on the
home by GitHub (`fact.api.home_admin`; a factory admin skips it), it reads the home (422 saying what the App lacks, 409
when a project has it already) and registers the project `onboarding`. A home with a valid `.fact/` makes it `active` at
once, with no task and no run (`fact.api.onboarding_activation`); else its setup task is opened and started, past the
factory pool's cap. A start that fails leaves the project and its task: the answer says why (`start_error`).

The setup itself is the project's AI edit: its page reads, starts, continues and discards it with
`/projects/{project}/edit` (`fact.api.routers.ai_edit`). `GET /projects/{project}/onboarding` adds whether the project
is still onboarding, and what is wrong with a `.fact/` its home has that does not make it live.

`POST /projects/{project}/abandon` stops the setup's run if one goes (terminated: nothing more of it happens), with
`close_pr` closes its PRs, closes the task as not planned and deletes the project, whose name is free again. The run and
the task belong to the factory project, so they stay.
"""

from datetime import UTC, datetime
from typing import Annotated

from fact.api import analytics_tasks, audit
from fact.api.ai_edit import create_setup_task, current_edit
from fact.api.auth import USER
from fact.api.auth.policy import home_admin, project
from fact.api.auth.resolvers import by_project
from fact.api.deps import get_session
from fact.api.home_admin import grant_registrant, require_home_admin
from fact.api.mirror.internal import MirrorInternalTasks
from fact.api.notification_resolve import of_task, resolve
from fact.api.onboarding import close_prs, open_prs, read_home, register
from fact.api.onboarding_activation import activate_if_ready, config_problem
from fact.api.project_delete import ProjectBusyError, delete_rows, publish
from fact.api.project_home import HomeError
from fact.api.projects import is_onboarding
from fact.api.routers.ai_edit import start_session
from fact.api.routers.projects import find_project, project_out
from fact.api.run_start import active_run_id
from fact.api.scheduler import run_ended
from fact.api.schemas import ProjectOut
from fact.api.stopped_run import record_stopped
from fact.api.temporal import temporal_client
from fact.api.temporal_namespaces import delete_namespace, ensure_namespace
from fact.core.factory_project import FACTORY_PROJECT, PROJECT_NAME, check_chosen_name
from fact.core.github import split_full_name
from fact.core.logging import get_logger
from fact.core.models import Project, Run
from fact.core.onboarding import OnboardingChoices
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.service import RPCError, RPCStatusCode

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1")  # each route declares its class

Session = Annotated[AsyncSession, Depends(get_session)]

ABANDONED = "abandoned"
PROJECT_NAME_MAX_CHARS = 200


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=PROJECT_NAME_MAX_CHARS, pattern=PROJECT_NAME)
    home: str = Field(max_length=300)  # GitHub "owner/repo", which will hold the project's `.fact/`
    # New project's options (`project.yaml`'s, which `scaffold` writes); a home with `.fact/project.yaml` keeps its own
    choices: OnboardingChoices = Field(default_factory=OnboardingChoices)

    @field_validator("home")
    @classmethod
    def _full_name(cls, value: str) -> str:
        split_full_name(value)
        return value

    @field_validator("name")
    @classmethod
    def _chosen(cls, value: str) -> str:
        return check_chosen_name(value)


class ProjectCreated(ProjectOut):
    """The project: `active` when its home had a valid `.fact/`, else `onboarding` with its setup task and run."""

    task_key: str | None = None  # `fact:_factory/edit-<n>`; None: live already, nothing to set up
    run_id: str | None = None  # None: live already, or the start failed, which `start_error` says
    start_error: str | None = None


class Onboarding(BaseModel):
    """Where a project's setup stands, beside its edit (`GET /projects/{project}/edit`)."""

    project: str
    status: str  # `onboarding`, or `active` once its home holds a valid `.fact/`
    # why the `.fact/` its home's default branch has does not make it live; None: it has none yet, or it is live
    config_problem: str | None = None


class AbandonIn(BaseModel):
    close_pr: bool = False  # also close the onboarding PRs the task's runs left open on GitHub


class Abandoned(BaseModel):
    task_key: str | None = None  # its setup task, closed
    stopped_run: str | None = None  # the onboarding run that was going, terminated
    closed_prs: list[str] = Field(default_factory=list)  # their URLs
    pr_errors: list[str] = Field(default_factory=list)  # the PRs that could not be closed, and why


@router.post("/projects", dependencies=[USER, home_admin()], status_code=status.HTTP_201_CREATED)
async def create_project(body: ProjectCreate, request: Request, session: Session) -> ProjectCreated:
    """Register the project; make it live if its home is set up already, else open its setup task and start it."""
    viewer, settings = request.state.viewer, request.app.state.settings
    confirmed = await require_home_admin(session, settings, viewer, body.home)
    if await session.scalar(select(Project).where(func.lower(Project.name) == body.name.lower())) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Project {body.name} exists already")
    same_home = select(Project.name).where(func.lower(Project.home_repo) == body.home.lower())
    if (other := await session.scalar(same_home)) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Project {other} has {body.home} as its home already")
    try:
        branch = await read_home(settings, body.home)
    except HomeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    try:
        project = await register(session, settings, body.name, body.home, branch, user_id=viewer.user_id)
        if confirmed:  # the registrant's role: no refresh reads an onboarding project
            viewer = await grant_registrant(session, viewer, project)
        await session.commit()
    except IntegrityError as exc:  # created meanwhile by another request
        raise HTTPException(status.HTTP_409_CONFLICT, f"Project {body.name} exists already") from exc
    await ensure_namespace(request.app.state.temporal, settings, project.name)  # its runs' once it is active
    detail = {"home": body.home, "choices": body.choices.model_dump(mode="json")}
    await audit.record(session, request, "project.create", body.name, project=project, detail=detail)
    analytics_tasks.project_registered(session, project, viewer.user_id, body.choices)
    await session.commit()
    if await activate_if_ready(request.app.state, session, project):
        return ProjectCreated(**(await project_out(session, project, viewer, settings)).model_dump())
    key = (await create_setup_task(session, body.name, "", body.choices)).key
    out = await project_out(session, project, viewer, settings)
    run_id, error = await _start(request, session, key)
    return ProjectCreated(**out.model_dump(), task_key=key, run_id=run_id, start_error=error)


async def _start(request: Request, session: AsyncSession, key: str) -> tuple[str | None, str | None]:
    """Start the setup's session; its run's id, or why it did not start."""
    try:
        started = await start_session(request, session, key)
    except HTTPException as exc:
        log.warning("onboarding_start_failed", task_key=key, error=str(exc.detail))
        return None, str(exc.detail)
    except Exception as exc:
        log.exception("onboarding_start_failed", task_key=key)
        return None, f"the setup did not start: {exc}"
    return started.run_id, None


@router.get("/projects/{project}/onboarding", dependencies=[USER, project("read", by_project())])
async def get_onboarding(project: str, request: Request, session: Session) -> Onboarding:
    """Return whether the project is onboarding, and what is wrong with the `.fact/` its home has, if anything."""
    row = await find_project(session, project)
    problem = await config_problem(request.app.state.settings, row) if is_onboarding(row) else None
    return Onboarding(project=row.name, status=row.status, config_problem=problem)


@router.post("/projects/{project}/abandon", dependencies=[USER, project("admin", by_project())])
async def abandon(
    project: str, body: AbandonIn, request: Request, session: Session, background: BackgroundTasks
) -> Abandoned:
    """Stop the setup's run if it goes, close its PRs (`close_pr`), close the task not planned, delete the project."""
    row = await find_project(session, project)
    if not is_onboarding(row):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Project {project} is not onboarding: delete it instead")
    state, name = request.app.state, row.name
    task = (await current_edit(session, name)).task
    answer = Abandoned()
    if task is not None:
        answer = await _close_setup(request, session, task.key, close_pr=body.close_pr)
    row = await session.scalar(select(Project).where(Project.id == row.id).with_for_update())
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {project}")
    actor = await audit.actor_of(session, request.state.viewer, row)  # before its roles go with it
    try:
        deleted = await delete_rows(session, row)
        await audit.record(session, actor, "project.abandon", project, detail={"stopped_run": answer.stopped_run})
        await session.commit()
    except ProjectBusyError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    publish(state.broker, deleted)
    background.add_task(delete_namespace, state.temporal, state.settings, name)
    if answer.stopped_run is not None:  # its slot is free: the factory pool's next task may start
        background.add_task(run_ended, state, FACTORY_PROJECT, answer.task_key)
    log.info("onboarding_abandoned", project=project, task_key=answer.task_key, stopped_run=answer.stopped_run)
    return answer


async def _close_setup(request: Request, session: AsyncSession, key: str, *, close_pr: bool) -> Abandoned:
    """Stop the setup's run, close its PRs when asked and close its task as not planned."""
    answer = Abandoned(task_key=key, stopped_run=await _stop(request, session, key))
    if close_pr:
        closed, answer.pr_errors = await close_prs(request.app.state.settings, await open_prs(session, key))
        answer.closed_prs = [pr.url or f"{pr.repo}#{pr.number}" for pr in closed]
    await MirrorInternalTasks(session).close(key, "not_planned")
    await resolve(session, of_task(key))  # nothing about an abandoned setup needs anyone any more
    return answer


async def _stop(request: Request, session: AsyncSession, key: str) -> str | None:
    """Terminate the task's active run, if any, and record it `stopped`; its id."""
    run_id = await active_run_id(session, FACTORY_PROJECT, key)
    run = await session.get(Run, run_id) if run_id is not None else None
    if run is None:
        return None
    client = await temporal_client(request)
    try:
        await client.get_workflow_handle(run.workflow_id).terminate(reason=ABANDONED)
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:  # already gone from Temporal: record it all the same
            detail = f"Temporal refused to stop {run.workflow_id}: {exc}"
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail) from exc
    await record_stopped(session, run, datetime.now(UTC))
    return run.id
