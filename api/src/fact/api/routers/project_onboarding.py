"""
New project's onboarding over HTTP (`docs/spec/12-integrations.md`, Onboarding a project; `fact.api.onboarding`).

`POST /projects` takes a name, a home and New project's choices (`OnboardingChoices`) and, once the person is `admin`
on the home by GitHub (`fact.api.home_admin`; a factory admin skips it), in one request registers the project
`onboarding` (its home read from GitHub for its default branch, nothing of its `.fact/` read), opens the factory
project's task `fact:_factory/onboard-<name>` with the choices stored on it, and starts it as Run now does (past the
pool's cap). A start that fails leaves the project and its task: the answer says why (`start_error`), and Restart
starts it again.

`GET /projects/{project}/onboarding` returns the onboarding task, its latest run, New project's choices and the pool
Connect a runner joins (`fact.api.onboarding_connect.connect_pool`). Restart,
`POST /projects/{project}/onboarding/restart`, is the project's admins' (the registrant has no role on the factory
project, whose `POST /runs` is a factory admin's): a new run of the task, which takes its stored choices.
`POST /projects/{project}/activate` (`service`: the `onboard` workflow calls it) makes the project `active` with the
repositories its home's `.fact/project.yaml` names, the home confirmed and any other waiting for an admin of it to
confirm it (`fact.api.repository_confirmations`), and creates fact's labels on its task repository when its tasks are
GitHub issues. `POST /projects/{project}/abandon` stops the onboarding run if it goes (terminated: nothing more of it
happens), with `close_pr` closes the onboarding PRs, closes the task as not planned and deletes the project, whose name
is free again. The run and the task belong to the factory project, so they stay.
"""

from datetime import UTC, datetime
from typing import Annotated

from fact.api import analytics_tasks, audit
from fact.api.auth import SERVICE, USER
from fact.api.auth.policy import home_admin, project, service
from fact.api.auth.resolvers import by_project
from fact.api.deps import get_session
from fact.api.home_admin import grant_registrant, require_home_admin
from fact.api.mirror.internal import MirrorInternalTasks
from fact.api.mirror.store import find
from fact.api.notification_resolve import of_task, resolve
from fact.api.onboarding import activate, close_prs, home_default_branch, open_prs, open_task, register, task_key
from fact.api.onboarding_connect import connect_pool
from fact.api.project_delete import ProjectBusyError, delete_rows, publish
from fact.api.project_home import HomeError
from fact.api.projects import is_onboarding
from fact.api.routers.projects import find_project, project_out
from fact.api.routers.run_outputs import outputs_by_run
from fact.api.routers.run_start import RunStart, RunStarted, start_task
from fact.api.run_schemas import RunOut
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
ONBOARD_WORKFLOW = "onboard"  # a restart names it: only the first start routes (the factory's `route` hook)
router = APIRouter(prefix="/api/v1")  # each route declares its class: `activate` is the workflow's

Session = Annotated[AsyncSession, Depends(get_session)]

ABANDONED = "abandoned"
PROJECT_NAME_MAX_CHARS = 200


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=PROJECT_NAME_MAX_CHARS, pattern=PROJECT_NAME)
    home: str = Field(max_length=300)  # GitHub "owner/repo", which will hold the project's `.fact/`
    # New project's options (`project.yaml`'s, which `scaffold` writes); a home with `.fact/project.yaml` keeps its own and uses only `runner_pool`'s answer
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
    """The project, `onboarding`, with its onboarding task and the run started for it."""

    task_key: str  # `fact:_factory/onboard-<name>`
    run_id: str | None = None  # None: the start failed, `start_error` says why
    start_error: str | None = None


class OnboardingTask(BaseModel):
    key: str
    title: str | None
    state: str  # `open` or `closed`
    close_reason: str | None = None  # `completed` once activated, `not_planned` once abandoned
    labels: list[str] = Field(default_factory=list)


class Onboarding(BaseModel):
    """The project's onboarding: its task in the factory project and the task's latest run (its cost the factory's)."""

    project: str
    status: str
    task: OnboardingTask
    run: RunOut | None = None
    # New project's choices, stored on the task (None: a task opened without them): Connect a runner's `--type`
    choices: OnboardingChoices | None = None
    # the pool Connect a runner makes its token for while it onboards (`connect_pool`); None once active or unreadable
    connect_pool: str | None = None


class AbandonIn(BaseModel):
    close_pr: bool = False  # also close the onboarding PRs the task's runs left open on GitHub


class Abandoned(BaseModel):
    task_key: str
    stopped_run: str | None = None  # the onboarding run that was going, terminated
    closed_prs: list[str] = Field(default_factory=list)  # their URLs
    pr_errors: list[str] = Field(default_factory=list)  # the PRs that could not be closed, and why


@router.post("/projects", dependencies=[USER, home_admin()], status_code=status.HTTP_201_CREATED)
async def create_project(body: ProjectCreate, request: Request, session: Session) -> ProjectCreated:
    """Register the project `onboarding`, open its onboarding task and start it, past the pool's cap."""
    viewer = request.state.viewer
    confirmed = await require_home_admin(session, request.app.state.settings, viewer, body.home)
    if await session.scalar(select(Project).where(func.lower(Project.name) == body.name.lower())) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Project {body.name} exists already")
    try:
        branch = await home_default_branch(request.app.state.settings, body.home)
    except HomeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    try:
        settings = request.app.state.settings
        project = await register(session, settings, body.name, body.home, branch, user_id=viewer.user_id)
        if confirmed:  # the registrant's role: no refresh reads an onboarding project
            viewer = await grant_registrant(session, viewer, project)
        await session.commit()
    except IntegrityError as exc:  # created meanwhile by another request
        raise HTTPException(status.HTTP_409_CONFLICT, f"Project {body.name} exists already") from exc
    await ensure_namespace(request.app.state.temporal, settings, project.name)  # its runs' once it is active
    key = (await open_task(session, body.name, body.home, body.choices)).key
    detail = {"home": body.home, "choices": body.choices.model_dump(mode="json")}
    await audit.record(session, request, "project.create", body.name, project=project, detail=detail)
    analytics_tasks.project_registered(session, project, viewer.user_id, body.choices)
    await session.commit()
    out = await project_out(session, project, viewer, settings)
    run_id, error = await _start(request, session, key)
    return ProjectCreated(**out.model_dump(), task_key=key, run_id=run_id, start_error=error)


async def _start(request: Request, session: AsyncSession, key: str) -> tuple[str | None, str | None]:
    """Start the onboarding task as Run now does; the run's id, or why it did not start."""
    try:
        body = RunStart(task_key=key, project=FACTORY_PROJECT)
        started = await start_task(request.app.state, body, session, user=request.state.viewer.user_id)
    except HTTPException as exc:
        log.warning("onboarding_start_failed", task_key=key, error=str(exc.detail))
        return None, str(exc.detail)
    except Exception as exc:
        log.exception("onboarding_start_failed", task_key=key)
        return None, f"the onboarding run did not start: {exc}"
    return started.run_id, None


@router.get("/projects/{project}/onboarding", dependencies=[USER, project("read", by_project())])
async def get_onboarding(project: str, request: Request, session: Session) -> Onboarding:
    """Return the project's onboarding task and its latest run; 404 when the project or the task is unknown."""
    row = await find_project(session, project)
    key = task_key(row.name)
    task = await find(session, key)
    if task is None or task.minimal:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Project {project} has no onboarding task {key}")
    query = select(Run).where(func.lower(Run.task_key) == key.lower()).order_by(Run.created_at.desc(), Run.id.desc())
    latest = await session.scalar(query.limit(1))
    run = None
    if latest is not None:
        outputs = (await outputs_by_run(session, [latest.id])).get(latest.id, [])
        run = RunOut.model_validate(latest).model_copy(update={"outputs": outputs})
    state = OnboardingTask(
        key=task.key,
        title=task.title,
        state=task.state,
        close_reason=task.close_reason if task.state == "closed" else None,
        labels=list(task.labels or []),
    )
    choices = OnboardingChoices.stored(task.onboarding_choices) if task.onboarding_choices else None
    pool = await _connect_pool(request, row)
    return Onboarding(project=row.name, status=row.status, task=state, run=run, choices=choices, connect_pool=pool)


async def _connect_pool(request: Request, row: Project) -> str | None:
    """Return the pool onboarding connects a runner to; None once the project is active, or when its home cannot be read."""
    if not is_onboarding(row):
        return None
    try:
        return await connect_pool(request.app.state.settings, row)
    except HomeError:
        return None


@router.post(
    "/projects/{project}/onboarding/restart",
    dependencies=[USER, project("admin", by_project())],
    status_code=status.HTTP_201_CREATED,
)
async def restart_onboarding(project: str, request: Request, session: Session) -> RunStarted:
    """Start a new run of the onboarding task, with its stored choices, as Run now does; 409 once it is not onboarding."""
    row = await find_project(session, project)
    if not is_onboarding(row):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Project {project} is not onboarding")
    body = RunStart(task_key=task_key(row.name), project=FACTORY_PROJECT)
    user = request.state.viewer.user_id
    started = await start_task(request.app.state, body, session, user=user, workflow=ONBOARD_WORKFLOW)
    await audit.record(session, request, "onboarding.restart", started.run_id, project=row)
    await session.commit()
    return started


@router.post("/projects/{project}/activate", dependencies=[SERVICE, service()])
async def activate_project(project: str, request: Request, session: Session) -> ProjectOut:
    """
    Make the project `active` with the repositories its home's `.fact/project.yaml` names; 422 when unreadable.

    A repository it names beyond the home waits for an admin of it to confirm it: no run gets a token for it until then.
    """
    row = await find_project(session, project)
    try:
        await activate(request.app.state.settings, session, row)
    except HomeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    await ensure_namespace(request.app.state.temporal, request.app.state.settings, row.name)  # its first runs'
    return await project_out(session, row, request.state.viewer, request.app.state.settings)


@router.post("/projects/{project}/abandon", dependencies=[USER, project("admin", by_project())])
async def abandon(
    project: str, body: AbandonIn, request: Request, session: Session, background: BackgroundTasks
) -> Abandoned:
    """Stop the onboarding run if it goes, close its PRs (`close_pr`), close the task not planned, delete the project."""
    row = await find_project(session, project)
    if not is_onboarding(row):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Project {project} is not onboarding: delete it instead")
    state, key, name = request.app.state, task_key(row.name), row.name
    answer = Abandoned(task_key=key, stopped_run=await _stop(request, session, key))
    if body.close_pr:
        closed, answer.pr_errors = await close_prs(state.settings, await open_prs(session, key))
        answer.closed_prs = [pr.url or f"{pr.repo}#{pr.number}" for pr in closed]
    await MirrorInternalTasks(session).close(key, "not_planned")
    await resolve(session, of_task(key))  # nothing about an abandoned onboarding needs anyone any more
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
        background.add_task(run_ended, state, FACTORY_PROJECT, key)
    log.info("onboarding_abandoned", project=project, task_key=key, stopped_run=answer.stopped_run)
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
