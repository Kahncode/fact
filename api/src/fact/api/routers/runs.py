from typing import Annotated, Any

from fact.api import analytics_runs
from fact.api.auth import RUNNER, SERVICE, USER
from fact.api.auth.access import listed_ids
from fact.api.auth.policy import listed, project, runner, service
from fact.api.auth.resolvers import by_project, by_run
from fact.api.auth.scope import require_run_pool
from fact.api.deps import get_artifacts, get_session
from fact.api.gate_chats import close_chats, end_chats
from fact.api.notification_resolve import gate_step_changed, run_changed
from fact.api.planning_sessions import session_run_ended
from fact.api.routers.run_outputs import outputs_by_run
from fact.api.run_detail import run_extras
from fact.api.run_holds import with_holds
from fact.api.run_rows import LIST_DEFAULT, LIST_MAX, ProjectRunFilter, RunFilter, count_rows, list_rows
from fact.api.run_schemas import (
    RunCreate,
    RunDetail,
    RunOut,
    RunRow,
    RunUpdate,
    StepCreate,
    StepOut,
    StepUpdate,
)
from fact.api.run_totals import close_running_steps, lock_run, recompute_totals
from fact.api.scheduler import run_ended
from fact.api.slots import clear
from fact.api.task_needs import run_needs
from fact.core.artifacts import ArtifactStore, InvalidArtifactKeyError, run_prefix, validate_key
from fact.core.enums import RunStatus, StepExecutor, StepStatus
from fact.core.models import Project, Run, Step
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]
Store = Annotated[ArtifactStore, Depends(get_artifacts)]


async def _run_or_404(session: AsyncSession, run_id: str) -> Run:
    run = await session.get(Run, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {run_id}")
    return run


async def _locked_run_or_404(session: AsyncSession, run_id: str) -> Run:
    """Return the run, its row locked until the transaction ends (`fact.api.run_totals.lock_run`)."""
    if not await lock_run(session, run_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {run_id}")
    return await _run_or_404(session, run_id)


async def _step_or_404(session: AsyncSession, step_id: str) -> Step:
    step = await session.get(Step, step_id)
    if step is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown step: {step_id}")
    return step


RUN_NULLABLE = {"outcome", "started_at", "ended_at"}
STEP_NULLABLE = {
    "outcome",
    "started_at",
    "ended_at",
    "cost_usd",
    "turns",
    "peak_context_tokens",
    "log_ref",
    "transcript_ref",
    "changes_ref",
    "outputs",
}


def _changes(body: BaseModel, nullable: set[str]) -> dict[str, Any]:
    """Fields the client set; an explicit null is ignored for NOT NULL columns."""
    return {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None or k in nullable}


async def _commit_unique(session: AsyncSession, detail: str) -> None:
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, detail) from exc


@router.post("/run-records", dependencies=[SERVICE, service()], status_code=status.HTTP_201_CREATED)
async def create_run(body: RunCreate, session: Session) -> RunOut:
    project = await session.scalar(select(Project).where(Project.name == body.project))
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {body.project}")
    run = Run(project_id=project.id, **body.model_dump(exclude={"project"}))
    session.add(run)
    await _commit_unique(session, f"Run already exists for workflow_id {body.workflow_id}")
    return RunOut.model_validate(run)


@router.patch("/runs/{run_id}", dependencies=[RUNNER, runner(run=True)])
async def update_run(
    run_id: str, body: RunUpdate, request: Request, session: Session, background: BackgroundTasks
) -> RunOut:
    """
    Update the run; once it ends, it gives its slot back and its pool's next start follows (`run_ended`).

    The notifications the change makes moot are resolved (`fact.api.notification_resolve.run_changed`).
    """
    run = await _run_or_404(session, run_id)
    await require_run_pool(request, session, run)
    was = run.status
    for field, value in _changes(body, RUN_NULLABLE).items():
        setattr(run, field, value)
    if run.status == RunStatus.FINISHED:
        await close_running_steps(session, run)
        clear(run)  # its slot goes to the pool's next start
    await run_changed(session, run, was)
    await session_run_ended(session, run, was)
    await analytics_runs.run_ended(session, run, was)
    ended = run.status == RunStatus.FINISHED and was != RunStatus.FINISHED
    chats = [chat.id for chat in await close_chats(session, run.id)] if ended else []  # its gates closed with it
    await session.commit()
    if ended:
        background.add_task(end_chats, request.app.state, chats)
        project = await session.scalar(select(Project.name).where(Project.id == run.project_id))
        if project is not None:
            background.add_task(run_ended, request.app.state, project, run.task_key)
    return RunOut.model_validate(run)


TOTAL_HEADER = "X-Total-Count"
TOTAL = {
    status.HTTP_200_OK: {
        "headers": {TOTAL_HEADER: {"description": "How many runs the filters match.", "schema": {"type": "integer"}}}
    }
}


@router.get("/runs", dependencies=[USER, listed()], responses=TOTAL)
async def list_runs(  # noqa: PLR0913 - the route's parameters
    request: Request,
    response: Response,
    session: Session,
    scope: Annotated[RunFilter, Query()],
    *,
    limit: Annotated[int, Query(ge=1, le=LIST_MAX)] = LIST_DEFAULT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[RunRow]:
    """
    Active runs first (any status but `finished`), then the newest: a page of at most `limit` after `offset`.

    Filters: `project`, `status`, `outcome`, `started_by`, `workflow_type`, `task_key`, `workflow_id`, and `since`
    (created at or after) and `until` (created before); and what Insights counts (`fact.api.run_predicates`):
    `version` (with one `workflow_type` and the `project`), `stage` (runs that reached it), `attempts` or
    `min_attempts` and `max_attempts` there, `failed_stage`, `needed_person`, `merge` and `bucket`. `sort` is `cost`
    or `duration` (the largest first), `newest` by default. The `X-Total-Count` header counts every run that matches.
    Each row adds its task's title, its current stage, its PRs and what holds it (its pool's pause). Only the runs of
    the viewer's own projects
    (`listed`).
    """
    listed_projects = listed_ids(request.state.viewer)
    response.headers[TOTAL_HEADER] = str(await count_rows(session, scope, listed_projects))
    rows = await list_rows(session, scope, limit, offset, listed_projects)
    return await with_holds(request.app.state.settings, session, rows)


@router.get(
    "/projects/{project}/runs", dependencies=[USER, project("read", by_project(), anonymous=True)], responses=TOTAL
)
async def list_project_runs(  # noqa: PLR0913 - the route's parameters
    project: str,
    request: Request,
    response: Response,
    session: Session,
    scope: Annotated[ProjectRunFilter, Query()],
    *,
    limit: Annotated[int, Query(ge=1, le=LIST_MAX)] = LIST_DEFAULT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[RunRow]:
    """Return the project's runs as `GET /runs?project=` does: the Runs page and Home of one project."""
    scope_of_project = RunFilter(**scope.model_dump(), project=project)
    response.headers[TOTAL_HEADER] = str(await count_rows(session, scope_of_project))
    rows = await list_rows(session, scope_of_project, limit, offset)
    return await with_holds(request.app.state.settings, session, rows)


@router.get("/runs/{run_id}", dependencies=[USER, project("read", by_run(), anonymous=True)])
async def get_run(run_id: str, request: Request, session: Session, store: Store) -> RunDetail:
    """Return the run page's run: the run, its manifest, its steps in order, its task, its PRs and its links."""
    run = await _run_or_404(session, run_id)
    order = (Step.queued_at, Step.started_at, Step.stage_id, Step.attempt)
    steps = (await session.scalars(select(Step).where(Step.run_id == run_id).order_by(*order))).all()
    outputs = (await outputs_by_run(session, [run_id])).get(run_id, [])
    out = RunOut.model_validate(run).model_copy(update={"outputs": outputs})
    viewer = request.state.viewer  # the route's policy read it
    extras = await run_extras(session, request.app.state.settings, store, run, outputs, viewer=viewer)
    return RunDetail(
        **out.model_dump(),
        **extras.model_dump(),
        manifest=run.manifest,
        end=run.end,
        steps=[StepOut.model_validate(s) for s in steps],
        needs=await run_needs(session, run_id),
    )


@router.post("/runs/{run_id}/steps", dependencies=[RUNNER, runner(run=True)], status_code=status.HTTP_201_CREATED)
async def create_step(run_id: str, body: StepCreate, session: Session, response: Response, request: Request) -> StepOut:
    """
    Create the step (201), or restart the row the same stage and attempt already has (200).

    An activity retried after its worker died posts the same step again: it takes the row over and finishes it.
    """
    await require_run_pool(request, session, await _run_or_404(session, run_id))
    run = await _locked_run_or_404(session, run_id)
    existing = await _existing_step(session, run_id, body)
    if existing is None:
        step = Step(run_id=run_id, status=_initial_status(body), **body.model_dump())
        session.add(step)
        try:
            await session.commit()
        except IntegrityError:  # the same step posted at the same moment: take over the row that won
            await session.rollback()
            run = await _locked_run_or_404(session, run_id)  # the rollback expired it and let the lock go
            existing = await _existing_step(session, run_id, body)
            if existing is None:
                raise
        else:
            return StepOut.model_validate(step)
    response.status_code = status.HTTP_200_OK
    for field, value in body.model_dump().items():
        setattr(existing, field, value)
    existing.status, existing.outcome, existing.ended_at = _initial_status(body), None, None
    await session.flush()
    await recompute_totals(session, run)  # a step that was finished leaves the totals until it finishes again
    await session.commit()
    return StepOut.model_validate(existing)


def _require_own_refs(run_id: str, body: StepUpdate) -> None:
    """Refuse (422) an artifact ref (log, transcript, changes) outside `runs/<the step's run>/`: no other run's file."""
    prefix = run_prefix(run_id) + "/"
    refs = (("log_ref", body.log_ref), ("transcript_ref", body.transcript_ref), ("changes_ref", body.changes_ref))
    for field, ref in refs:
        if ref is None:
            continue
        try:
            validate_key(ref)
        except InvalidArtifactKeyError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{field}: {exc}") from exc
        if not ref.startswith(prefix):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{field} must be under {prefix}")


def _initial_status(body: StepCreate) -> StepStatus:
    return StepStatus.RUNNING if body.started_at else StepStatus.QUEUED


async def _existing_step(session: AsyncSession, run_id: str, body: StepCreate) -> Step | None:
    query = select(Step).where(Step.run_id == run_id, Step.stage_id == body.stage_id, Step.attempt == body.attempt)
    return await session.scalar(query)


@router.patch("/steps/{step_id}", dependencies=[RUNNER, runner(run=True)])
async def update_step(
    step_id: str, body: StepUpdate, session: Session, request: Request, background: BackgroundTasks
) -> StepOut:
    step = await _step_or_404(session, step_id)
    await require_run_pool(request, session, await _run_or_404(session, step.run_id))
    _require_own_refs(step.run_id, body)
    run = await _locked_run_or_404(session, step.run_id)
    await session.refresh(step)  # as it stands now the run is ours: a writer we waited for may have changed it
    was = step.status
    changes = _changes(body, STEP_NULLABLE)
    if body.instructions is not None:  # stored as JSON: its times as text
        changes["instructions"] = [each.model_dump(mode="json") for each in body.instructions] or None
    for field, value in changes.items():
        setattr(step, field, value)
    await session.flush()
    # Always recompute: a step moving out of finished must also leave the totals.
    await recompute_totals(session, run)
    await gate_step_changed(session, step, was)  # an answered gate's `gate_waiting` is resolved
    chats = await _answered_gate_chats(session, step, was)
    await session.commit()
    if chats:
        background.add_task(end_chats, request.app.state, chats)
    return StepOut.model_validate(step)


async def _answered_gate_chats(session: AsyncSession, step: Step, was: str) -> list[str]:
    """Close the chat of a gate whose step just finished (`fact.api.gate_chats`); return its open runs to stop."""
    gate_id = (step.outputs or {}).get("gate_id")
    if step.executor != StepExecutor.GATE or step.status != StepStatus.FINISHED or was == StepStatus.FINISHED:
        return []
    return [chat.id for chat in await close_chats(session, step.run_id, gate_id)] if isinstance(gate_id, str) else []
