"""
`POST /api/v1/runs`: start the project's workflow for a task; `start_task` is also how `start_next` starts.

`start_task` with `plan` starts the project's planning workflow (`workflows.plan`) instead, the run's trigger `plan`:
Plan, New task and Continue (`fact.api.routers.planning`). A planning session task runs nothing else, so `POST /runs`
refuses one. A planning run continuing an uncommitted session gets its stored proposal (`RunInput.proposal`). An AI edit's session
task (the factory's, `fact:_factory/edit-<n>`) runs its own workflow, `edit`, as its planning, on the pool of the project
it works for (`FoundTask.works_for`, recorded as `Run.for_project_id`).

A scheduled task's start, by the scheduler or Run now, consumes its fire: the transaction that records the run clears
its due marker (`due_since`), and a start that never reached Temporal gives it back. The scheduler starts one only
while it is due.

Every start takes the task's pending instructions for its next run (`fact.api.run_instructions`), a Run now's own
`instructions` stored first: the run gets them in `RunInput.instructions`, and they are taken only once Temporal took it.
"""

from dataclasses import replace
from typing import Annotated, Any

from fact.api import audit, run_instructions
from fact.api.auth import USER
from fact.api.auth.policy import factory_admin
from fact.api.authors import author_of
from fact.api.deps import get_session
from fact.api.dry_start import DryStart, dry_bases, dry_input
from fact.api.notification_resolve import run_created
from fact.api.planning_sessions import latest_draft
from fact.api.projects import registered
from fact.api.route_start import route_start
from fact.api.routing import pinned
from fact.api.run_start import (
    FoundTask,
    StartError,
    active_run_id,
    admitted_workspace,
    find_task,
    latest_handoff,
    run_input,
    run_number,
    temporal_link,
    workflow_type,
)
from fact.api.run_start_checks import _planning, _release, _works_for_pool, scheduler_refusal
from fact.api.run_start_internal import find_internal
from fact.api.run_start_rows import RESERVE_ATTEMPTS, _mark_start_failed, _reserve, _trigger
from fact.api.task_ref import TaskReadError
from fact.api.temporal import connect_temporal
from fact.core.activity_contract import workflow_queue
from fact.core.artifacts import ArtifactStore
from fact.core.config_files import ConfigError
from fact.core.conversation import RunInstruction
from fact.core.enums import StartedBy
from fact.core.generations import refused_incompatible
from fact.core.hooks import RouteTrigger
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Project
from fact.core.pools import RunnerPoolSettings
from fact.core.project_config import incompatible, project_pool
from fact.core.settings import Settings
from fact.core.tasks import is_internal, is_session_task
from fact.core.tasks.issue_trust import describe
from fact.core.temporal_namespaces import project_namespace
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State
from temporalio.client import Client
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1", dependencies=[USER, factory_admin()])

Session = Annotated[AsyncSession, Depends(get_session)]


class RunStart(BaseModel):
    task_key: str
    project: str | None = None
    override_deps: bool = False
    # the scheduler's start (`started_by` `scheduler`; any other is a person's): 409 unless the scheduler may still start
    # it (`scheduler_refusal`)
    scheduled: bool = False
    # false: the new run gets no handoff note, as after a forced stop (its last run wrote none, and an older run's note
    # predates the work it pushed)
    handoff: bool = True
    # a person's instructions for this run (Run now): stored pending just before the start, which takes them with any
    # a release left (`fact.api.run_instructions`)
    instructions: str = Field(default="", max_length=run_instructions.INSTRUCTIONS_MAX_CHARS)


class RunStarted(BaseModel):
    run_id: str
    workflow_id: str
    workflow_type: str
    project: str
    temporal_url: str


async def _find(settings: Settings, session: AsyncSession, body: RunStart, *, plan: bool = False) -> FoundTask:
    try:
        if is_internal(body.task_key):  # its subject may be onboarding
            projects = await registered(session, onboarding=True)
            found = await find_internal(settings, session, projects, body.task_key, body.project)
        else:
            projects = await registered(session)
            found = await find_task(settings, projects, body.task_key, body.project, trust=not plan)
    except StartError as exc:
        raise HTTPException(exc.status, exc.detail) from exc
    except ConfigError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except TaskReadError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    found = await admitted_workspace(session, found)
    # the worker refuses the project's version (by the API's checkout, or as its newest generation reported): its run
    # would never start
    mismatch = incompatible(found.config)
    if reason := str(mismatch) if mismatch else refused_incompatible(settings.data_dir, found.ref.name):
        raise HTTPException(status.HTTP_409_CONFLICT, f"{reason}: no run of it starts")
    if found.check.closed:  # every start, scheduled or manual: the mirror may predate the close
        raise HTTPException(status.HTTP_409_CONFLICT, f"{body.task_key} is closed: reopen it to run it again")
    if (untrusted := found.check.untrusted) is not None:  # every start but a planning session's
        detail = {"message": f"fact will not run {body.task_key}: {describe(untrusted)}", "untrusted": untrusted.how}
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    ancestor = found.check.gated_by
    if ancestor and not body.override_deps:
        message = f"{body.task_key} is under {ancestor}, which is not marked ready"
        raise HTTPException(status.HTTP_409_CONFLICT, {"message": message, "not_ready_ancestor": ancestor})
    missing = found.check.missing_deps
    if missing and not body.override_deps:
        detail = {"message": f"{body.task_key} has unfinished dependencies", "missing_deps": missing}
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    return found


async def _task_to_start(
    settings: Settings, session: AsyncSession, body: RunStart, *, plan: bool, workflow: str | None
) -> FoundTask:
    """Find the task, with the workflow it names (`workflow`, planning's); a session task runs only its planning."""
    found = await _find(settings, session, body, plan=plan)
    if workflow is not None:
        found = replace(found, workflow=workflow)
    if plan:
        return _planning(found)
    if is_session_task(found.check.task.key):
        detail = f"{found.check.task.key} is a planning session: it only runs its planning (Plan on its page)"
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    return found


async def _routed(  # noqa: PLR0913 - the start's facts
    settings: Settings,
    session: AsyncSession,
    client: Client,
    found: FoundTask,
    *,
    pool: RunnerPoolSettings,
    body: RunStart,
    trigger: RouteTrigger,
) -> tuple[FoundTask, dict[str, Any]]:
    """
    Refuse a start the scheduler may no longer make or a task with an active run, then route it.

    Return the task with its workflow and the start's pin: the version that routed it, so routing and running read the
    same `.fact/` (none for a task naming its workflow).
    """
    if body.scheduled and (refusal := await scheduler_refusal(session, settings, found)):
        raise HTTPException(status.HTTP_409_CONFLICT, refusal)
    if active := await active_run_id(session, found.ref.name, found.check.task.key):
        detail = f"{found.check.task.key} already has an active run: {active} (stop it first, on its run page)"
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    routed = await route_start(settings, session, client, found, pool, scheduled=body.scheduled, trigger=trigger)
    if routed is None:
        return found, {}
    return replace(found, workflow=routed.workflow), {"versioning_override": pinned(found.ref.name, routed.build_id)}


def _route_trigger(*, scheduled: bool, plan: bool, restart: bool) -> RouteTrigger:
    """Say what started the run, as the `route` hook reads it (`TaskInfo.trigger`)."""
    if restart:
        return "restart"
    return _trigger(scheduled=scheduled, plan=plan).value  # type: ignore[return-value] - a value of both


@router.post("/runs", status_code=status.HTTP_201_CREATED)
async def start_run(body: RunStart, request: Request, session: Session) -> RunStarted:
    """Start the task's workflow; the new run gets the handoff note its last run left (`RunInput.handoff_ref`)."""
    viewer = request.state.viewer.user_id
    started = await start_task(request.app.state, body, session, user=viewer, author=await author_of(request, session))
    project = await session.scalar(select(Project).where(Project.name == started.project))
    await audit.record(session, request, "run.start", started.run_id, project=project)
    await session.commit()
    return started


async def start_task(  # noqa: PLR0913 - the start's options, each a keyword
    state: State,
    body: RunStart,
    session: AsyncSession,
    *,
    plan: bool = False,
    user: int | None = None,
    author: str = "",
    opening_context: str = "",
    workflow: str | None = None,
    restart: bool = False,
    message: str = "",
    dry: DryStart | None = None,
) -> RunStarted:
    """
    `POST /runs` without HTTP (`start_next` calls it directly); refusals raise `HTTPException`.

    With `plan`, the project's planning workflow runs on the task, a session task's only workflow. `user` is the person who
    starts it (`runs.started_by_user`), None for the scheduler or the factory itself; `author` names them on
    `body.instructions`. The run gets every instruction pending for the task (`fact.api.run_instructions`), and
    `opening_context` as `RunInput.opening_context` (AI edit's continuation of an open PR), and `message`, said by
    `author`, as `RunInput.resume_message` (a chat's message that resumes its draft: its first turn's prompt).

    A task naming no workflow is routed by its project's `route` hook (`fact.api.route_start`; `workflow` names one
    instead, an onboarding restart's), its trigger `restart` with `restart` (a lost run started again), and its run
    started pinned to the version that routed it. `dry`: a dry run from its base SHAs (`fact.api.dry_start`), which
    releases no hold and gets no handoff note.
    """
    settings: Settings = state.settings
    store: ArtifactStore = state.artifacts
    found = await _task_to_start(settings, session, body, plan=plan, workflow=workflow)
    works_pool = await _works_for_pool(state, found)
    namespace = project_namespace(settings.temporal, found.ref.name)  # the run's project's (`_factory`: the factory's)
    client = await connect_temporal(state.temporal, namespace)  # after the checks: a refusal needs no Temporal
    pool = works_pool or project_pool(found.ref.name, found.config)
    trigger = _route_trigger(scheduled=body.scheduled, plan=plan, restart=restart)
    found, pin = await _routed(settings, session, client, found, pool=pool, body=body, trigger=trigger)
    wf_type = workflow_type(found)
    bases = dry_bases(found, dry)
    if not body.scheduled and found.check.task.needs_human and not bases:
        await _release(settings, session, found)
    # pending until a start takes them: this one, or the next if it fails
    await run_instructions.add(session, found.ref.name, found.check.task.key, author, body.instructions)
    await session.commit()
    for _ in range(RESERVE_ATTEMPTS):
        run = await _reserve(session, found, wf_type, scheduled=body.scheduled, plan=plan, user=user, dry=bool(bases))
        given = await run_instructions.pending(session, run.project_id, run.task_key)
        wants_handoff = body.handoff and not found.scheduled and not bases  # each scheduled or dry run is new work
        handoff = await latest_handoff(session, store, run.project_id, run.task_key) if wants_handoff else None
        draft = await latest_draft(session, run.project_id, run.task_key) if plan else None  # Resume planning
        link, started_by = temporal_link(settings, namespace, run.workflow_id), StartedBy(run.started_by)
        number = run_number(run.workflow_id)
        spec = run_input(
            found,
            run.id,
            link,
            handoff,
            started_by,
            number=number,
            idle_stop=settings.interactive.idle_stop,
            runner_workflow=pool.runner_workflow,
            job_deadline_margin=pool.job_deadline_margin,
            proposal=draft.proposal if draft else None,
            resumed_session=draft.saved if draft else None,
            runner_pool=works_pool.name if works_pool else None,
        ).model_copy(
            update={
                "instructions": [each.instruction for each in given],
                "opening_context": opening_context,
                "resume_message": RunInstruction(author=author, at=utcnow(), text=message) if message else None,
            }
        )
        spec = dry_input(spec, bases)
        try:
            await client.start_workflow(
                wf_type, spec, id=run.workflow_id, task_queue=workflow_queue(found.ref.name), **pin
            )
        except WorkflowAlreadyStartedError:
            await _mark_start_failed(
                session, run, found
            )  # the id is taken in Temporal only: keep it used, take the next
            continue
        except Exception as exc:
            await _mark_start_failed(session, run, found)
            if isinstance(exc, RPCError):
                raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Temporal refused the start: {exc}") from exc
            raise
        break
    else:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Workflow ids for {found.check.task.key} are taken in Temporal")
    await run_instructions.take(session, run, given)
    if not bases:  # a dry run leaves a person's notifications alone: no real run of the task happened
        await run_created(session, run)  # the earlier runs' failures and usage waits no longer apply
    await session.commit()
    log.info("run_started", run_id=run.id, workflow_id=run.workflow_id, workflow_type=wf_type, handoff=handoff)
    return RunStarted(
        run_id=run.id,
        workflow_id=run.workflow_id,
        workflow_type=wf_type,
        project=found.ref.name,
        temporal_url=temporal_link(settings, namespace, run.workflow_id),
    )
