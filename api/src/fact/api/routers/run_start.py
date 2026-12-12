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
from fact.api.failure_cap import held_runs
from fact.api.mirror import store as mirror_store
from fact.api.notification_resolve import run_created
from fact.api.planning_sessions import latest_draft
from fact.api.pools import pool_load, read_member
from fact.api.projects import is_paused, registered
from fact.api.route_start import route_start
from fact.api.routing import pinned
from fact.api.run_counts import run_histories
from fact.api.run_start import (
    FoundTask,
    StartError,
    active_run_id,
    admitted_workspace,
    find_internal,
    find_task,
    latest_handoff,
    next_run_number,
    run_experiments,
    run_input,
    run_number,
    temporal_link,
    workflow_id,
    workflow_type,
)
from fact.api.schedule_switch import is_off
from fact.api.slots import clear
from fact.api.task_ref import TaskReadError
from fact.api.task_sources import key_source
from fact.api.temporal import connect_temporal
from fact.core.activity_contract import workflow_queue
from fact.core.artifacts import ArtifactStore
from fact.core.config_files import ConfigError
from fact.core.enums import RunOutcome, RunStatus, RunTrigger, StartedBy
from fact.core.experiments import dump
from fact.core.generations import refused_incompatible
from fact.core.holds import NEEDS_HUMAN, RELEASE_HINT
from fact.core.hooks import RouteTrigger
from fact.core.logging import get_logger
from fact.core.model_columns import new_id
from fact.core.models import Project, Run
from fact.core.pools import RunnerPoolSettings, find_pool
from fact.core.project_config import incompatible, project_pool
from fact.core.scheduler import run_history_hold
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import is_internal, is_session_task
from fact.core.tasks.issue_trust import describe
from fact.core.temporal_namespaces import project_namespace
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State
from temporalio.client import Client
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1", dependencies=[USER, factory_admin()])

Session = Annotated[AsyncSession, Depends(get_session)]
RESERVE_ATTEMPTS = 3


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


async def scheduler_refusal(session: AsyncSession, settings: Settings, found: FoundTask) -> str:
    """
    Why the scheduler may no longer start this task; "" if it may.

    Its project paused, a scheduled task not due, a task carrying `fact:needs-human`, a run in progress, the failure
    cap, or the runner pool it names at its `max_concurrent_runs` (the active runs of every
    project on it), or a pool the factory settings do not define: the API stays the authority even when the mirror is
    stale.
    """
    key = found.check.task.key
    if await is_paused(session, found.ref.name):
        return f"project {found.ref.name} is paused: resume it, or start {key} with Run now on its Tasks page"
    if found.scheduled and found.due_since is None:
        return f"{key} is not due: it starts at its next fire, or with Run now on its Tasks page"
    if found.check.task.needs_human:
        return f"{key} carries `{NEEDS_HUMAN}`: {RELEASE_HINT}"
    history = (await run_histories(session, found.ref.name, key)).get((found.ref.name, key), [])
    offered, failed, hold = run_history_hold(history, settings.concurrency.max_failed_runs)
    if not offered:
        return f"{key} already has a run"
    if hold and history[0].run_id not in await held_runs(session, [history[0].run_id]):
        return f"{key} failed {failed} runs in a row: start it with Run now on its Tasks page"  # unless a person removed its label
    return await _pool_full(session, settings, found)


async def _pool_full(session: AsyncSession, settings: Settings, found: FoundTask) -> str:
    """Why the project's runner pool takes no scheduled start: at its cap."""
    pool = project_pool(found.ref.name, found.config)
    if await pool_load(settings, session, pool.name) >= pool.max_concurrent_runs:
        return f"runner pool {pool.name} max_concurrent_runs {pool.max_concurrent_runs} reached"
    return ""


async def _release(settings: Settings, session: AsyncSession, found: FoundTask) -> None:
    """Remove `fact:needs-human` from a task a person starts (Run now), so its hold is lifted first."""
    key = found.check.task.key
    try:
        async with key_source(settings, session, found.ref, key) as source:
            if source is not None:
                await source.set_labels(key, add=[], remove=[NEEDS_HUMAN])
        await session.commit()  # an internal task's label is on its row
    except (ConfigError, TaskReadError) as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"cannot remove {NEEDS_HUMAN} from {key}: {exc}") from exc
    log.info("task_released", task_key=key)


def _trigger(*, scheduled: bool, plan: bool) -> RunTrigger:
    if plan:
        return RunTrigger.PLAN
    return RunTrigger.SCHEDULER if scheduled else RunTrigger.MANUAL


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


def _planning(found: FoundTask) -> FoundTask:
    """
    Return the task to run with the project's planning workflow; 422 when the project names none.

    A session task naming its own workflow (an AI edit's, the factory's `edit`) runs that one.
    """
    if found.workflow is not None and is_session_task(found.check.task.key):
        return found
    workflow = found.config.workflows.plan
    if workflow is None:
        detail = f"Project {found.ref.name} names no planning workflow: set `workflows.plan` in its .fact/project.yaml"
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)
    return replace(found, workflow=workflow)


async def _works_for_pool(state: State, found: FoundTask) -> RunnerPoolSettings | None:
    """
    Return the pool of the project an AI edit works for (`FoundTask.works_for`), None for any other run; 409 without one.

    The pool its `.fact/project.yaml` names, or last named when it cannot be read now (`read_member`): AI edit works on
    a refused `.fact/`. A `github` pool is refused: its job loads the project's own version, never the factory's.
    """
    ref = found.works_for
    if ref is None:
        return None
    settings: Settings = state.settings
    member = await read_member(settings, ref)
    pool = find_pool(member.pools, member.pool)
    if pool is None:
        detail = f"project {ref.name} names no runner pool fact knows ({member.pool or 'its .fact/project.yaml was never read'})"
        raise HTTPException(status.HTTP_409_CONFLICT, f"{detail}: AI edit runs on its pool")
    if pool.runner_workflow is not None:
        detail = f"project {ref.name} runs on the `{pool.type}` pool {pool.name}, where AI edit cannot run yet"
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    return pool


async def _reserve(  # noqa: PLR0913 - the run's fields
    session: AsyncSession, found: FoundTask, wf_type: str, *, scheduled: bool, plan: bool, user: int | None
) -> Run:
    """
    Insert the run as `queued` under the next free workflow id; its first activity updates this row.

    The same commit clears a scheduled task's due marker: this run consumes its fire.
    """
    project = await session.scalar(select(Project).where(Project.name == found.ref.name))
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Project {found.ref.name} is not in the database")
    task = found.check.task
    mirrored = await mirror_store.find(session, task.key)  # its row, once the mirror has it
    for _ in range(RESERVE_ATTEMPTS):
        wf_id = workflow_id(task.key, await next_run_number(session, task.key))
        run_id = new_id()
        run = Run(
            id=run_id,
            workflow_id=wf_id,
            project_id=project.id,
            task_key=task.key,
            workflow_type=wf_type,
            status=RunStatus.QUEUED,
            complexity=task.complexity,
            trigger=_trigger(scheduled=scheduled, plan=plan),
            started_by=StartedBy.SCHEDULER if scheduled else StartedBy.PERSON,
            started_by_user=user,
            experiments=dump(run_experiments(found, run_id)),  # the same assignment `run_input` passes
            task_id=mirrored.id if mirrored else None,
            for_project_id=await _project_id(session, found.works_for),
        )
        session.add(run)
        if mirrored is not None and is_internal(task.key):
            mirrored.due_since = None
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()  # another start took this number: take the next one
            continue
        return run
    raise HTTPException(status.HTTP_409_CONFLICT, f"Could not reserve a workflow id for {task.key}")


async def _project_id(session: AsyncSession, ref: ProjectRef | None) -> int | None:
    """Return the id of the project a run works for (`Run.for_project_id`), None for none."""
    if ref is None:
        return None
    return await session.scalar(select(Project.id).where(Project.name == ref.name))


async def _mark_start_failed(session: AsyncSession, run: Run, found: FoundTask) -> None:
    """
    Keep the row, finished and failed, so its workflow id stays used; a scheduled task's fire is due again.

    A start that timed out may still have reached Temporal: its first activity then finds this row and updates it.
    """
    run.status = RunStatus.FINISHED
    run.outcome = RunOutcome.FAILED
    clear(run)  # it never ran: its slot is free at once
    row = await session.get(MirroredTask, run.task_id) if run.task_id is not None else None
    if row is not None and found.due_since is not None and row.due_since is None and not is_off(row):
        row.due_since = found.due_since  # the run never started: it consumed no fire (none while switched off)
    await session.commit()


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
) -> RunStarted:
    """
    `POST /runs` without HTTP (`start_next` calls it directly); refusals raise `HTTPException`.

    With `plan`, the project's planning workflow runs on the task, a session task's only workflow. `user` is the person who
    starts it (`runs.started_by_user`), None for the scheduler or the factory itself; `author` names them on
    `body.instructions`. The run gets every instruction pending for the task (`fact.api.run_instructions`), and
    `opening_context` as `RunInput.opening_context` (AI edit's continuation of an open PR).

    A task naming no workflow is routed by its project's `route` hook (`fact.api.route_start`; `workflow` names one
    instead, an onboarding restart's), its trigger `restart` with `restart` (a lost run started again), and its run
    started pinned to the version that routed it.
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
    if not body.scheduled and found.check.task.needs_human:
        await _release(settings, session, found)
    # pending until a start takes them: this one, or the next if it fails
    await run_instructions.add(session, found.ref.name, found.check.task.key, author, body.instructions)
    await session.commit()
    for _ in range(RESERVE_ATTEMPTS):
        run = await _reserve(session, found, wf_type, scheduled=body.scheduled, plan=plan, user=user)
        given = await run_instructions.pending(session, run.project_id, run.task_key)
        wants_handoff = body.handoff and not found.scheduled  # each scheduled run is new work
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
        ).model_copy(update={"instructions": [each.instruction for each in given], "opening_context": opening_context})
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
