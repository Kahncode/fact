"""
`POST /api/v1/runs`: start the project's workflow for a task; `start_task` is also how `start_next` starts.

`start_task` with `plan` starts the project's planning workflow (`workflows.plan`) instead, the run's trigger `plan`:
Plan, New task and Continue (`fact.api.routers.planning`). A planning session task runs nothing else, so `POST /runs`
refuses one. A planning run continuing an uncommitted session gets its stored proposal (`RunInput.proposal`). An AI edit's
session task (`fact:<project>/edit-<n>`) runs its own workflow, the built-in `edit`, as its planning: a built-in
workflow's run goes to the project's `builtin-<project>` queue (`fact.core.builtin_workflows`), recorded `built_in`.

A scheduled task's start, by the scheduler or Run now, consumes its fire: the transaction that records the run clears
its due marker (`due_since`), and a start that never reached Temporal gives it back. The scheduler starts one only
while it is due.

A project's `member` starts its runs (Run now): the route's policy is `write` on the project its body names
(`fact.api.auth.resolvers.by_start`), and the start looks for the task in that project alone, so a task of another
project is not found. The fields only the factory's own processes set (`FACTORY_FIELDS`: a scheduled start, overriding
dependencies, no handoff note) are a factory admin's or the service's alone.

Every start takes the task's pending instructions for its next run (`fact.api.run_instructions`), a Run now's own
`instructions` stored first: the run gets them in `RunInput.instructions`, and they are taken only once Temporal took it.
"""

from dataclasses import replace
from typing import Annotated, Any

from fact.api import analytics_runs, audit, run_instructions
from fact.api.auth import USER
from fact.api.auth.access import is_factory_admin
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_start
from fact.api.authors import author_of
from fact.api.chat_choices import start_pick
from fact.api.deps import get_session
from fact.api.dry_start import BenchmarkStart, DryStart, dry_bases, dry_input
from fact.api.forced_starts import with_forced
from fact.api.notification_resolve import run_created
from fact.api.planning_sessions import latest_draft
from fact.api.route_start import route_start
from fact.api.routing import pinned
from fact.api.run_start import (
    FoundTask,
    active_run_id,
    run_input,
    run_number,
    workflow_type,
)
from fact.api.run_start_checks import _release, builtin_pool, scheduler_refusal
from fact.api.run_start_find import task_to_start
from fact.api.run_start_rows import RESERVE_ATTEMPTS, _mark_start_failed, _reserve, _route_trigger
from fact.api.task_branches import start_handoff
from fact.api.temporal import connect_temporal
from fact.api.upgrade_hold import refuse_if_held
from fact.core.activity_contract import workflow_queue
from fact.core.artifacts import ArtifactStore
from fact.core.benchmarks import Forced
from fact.core.builtin_workflows import builtin_queue
from fact.core.conversation import RunInstruction
from fact.core.enums import StartedBy
from fact.core.hooks import RouteTrigger
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Project
from fact.core.pools import RunnerPoolSettings
from fact.core.project_config import project_pool
from fact.core.run_links import run_link
from fact.core.settings import Settings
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
router = APIRouter(prefix="/api/v1", dependencies=[USER, project("write", by_start())])

Session = Annotated[AsyncSession, Depends(get_session)]


class RunStart(BaseModel):
    task_key: str
    project: str | None = None
    override_deps: bool = False
    # the scheduler's start (`started_by` `scheduler`; any other but a restart is a person's): 409 unless the scheduler
    # may still start it (`scheduler_refusal`)
    scheduled: bool = False
    # false: the new run gets no handoff note, as after a forced stop (its last run wrote none, and an older run's note
    # predates the work it pushed)
    handoff: bool = True
    # a person's instructions for this run (Run now): stored pending just before the start, which takes them with any
    # a release left (`fact.api.run_instructions`)
    instructions: str = Field(default="", max_length=run_instructions.INSTRUCTIONS_MAX_CHARS)
    # fact's own restart of this run of the task (a lost run, an upgrade's), no person's start: a pause and the budget
    # hold it, and it waits for a slot. It forces the variant that run had forced (`fact.api.forced_starts`)
    restart_of: str | None = Field(default=None, max_length=32)


# each field only the factory's own processes set, with the value a person's start has (the UI's Run now sends it)
FACTORY_FIELDS: dict[str, object] = {"override_deps": False, "scheduled": False, "handoff": True, "restart_of": None}


def factory_fields(body: RunStart) -> list[str]:
    """Return the fields of `body` set away from a person's start: only a factory admin or the service may set them."""
    return [name for name, value in FACTORY_FIELDS.items() if getattr(body, name) != value]


class RunStarted(BaseModel):
    run_id: str
    workflow_id: str
    workflow_type: str
    project: str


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


@router.post("/runs", status_code=status.HTTP_201_CREATED)
async def start_run(body: RunStart, request: Request, session: Session) -> RunStarted:
    """
    Start the task's workflow; the new run gets the handoff note its last run left (`RunInput.handoff_ref`).

    The task is looked for in the project the policy resolved alone (an operator naming none: in every project); a
    field only the factory sets is 403 for anyone but a factory admin or the service.
    """
    viewer = request.state.viewer
    if not is_factory_admin(viewer) and (reserved := factory_fields(body)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Only a factory admin may set {', '.join(reserved)}")
    if (resolved := getattr(request.state, "project", None)) is not None:  # none: an operator's start by key alone
        body = body.model_copy(update={"project": resolved.name})
    author = await author_of(request, session)
    started = await start_task(request.app.state, body, session, user=viewer.user_id, author=author)
    project_row = await session.scalar(select(Project).where(Project.name == started.project))
    await audit.record(session, request, "run.start", started.run_id, project=project_row)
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
    message: str = "",
    dry: DryStart | None = None,
    scores_runs: list[str] | None = None,
    benchmark: BenchmarkStart | None = None,
    choice: str | None = None,
    run_id: str | None = None,
    forced: Forced | None = None,
) -> RunStarted:
    """
    `POST /runs` without HTTP (`start_next` calls it directly); refusals raise `HTTPException`.

    With `plan`, the project's planning workflow runs on the task, a session task's only workflow. `user` is the person who
    starts it (`runs.started_by_user`), None for the scheduler or the factory itself; `author` names them on
    `body.instructions`. The run gets every instruction pending for the task (`fact.api.run_instructions`), and
    `opening_context` as `RunInput.opening_context` (AI edit's continuation of an open PR), and `message`, said by
    `author`, as `RunInput.resume_message` (a chat's message that resumes its draft: its first turn's prompt), and
    `choice`, the chat's pick among its step's choices (`fact.api.chat_choices.start_pick`, which refuses a bad one).
    A planning start leaves a hold as it is: `fact:needs-human` stays, and so does its `task_held` (`run_created`).

    A task naming no workflow is routed by its project's `route` hook (`fact.api.route_start`; `workflow` names one
    instead, an onboarding restart's), its trigger `restart` with `body.restart_of`, and its run started pinned to the version that routed it. `dry`: a dry run from its base SHAs (`fact.api.dry_start`), which
    releases no hold and gets no handoff note; `scores_runs`, with `dry`, a scoring run of those runs (trigger `score`,
    `RunInput.scores_runs`, `fact.api.scoring_starts`); `benchmark`, with `dry`, a benchmark run of its point
    (trigger `benchmark`, `fact.api.benchmark_starts`): fresh, it takes none of the task's pending instructions, and
    gets the variant its point forces. `run_id`: the id of the session prepared while its person typed, which the run
    takes (`fact.api.prepared_sessions`). `forced`: the variant Run on a task forces (`fact.api.forced_starts`).
    """
    settings: Settings = state.settings
    store: ArtifactStore = state.artifacts
    await refuse_if_held(session)  # the kill switch or a breaking upgrade: nothing starts, a person's start included
    found = await task_to_start(settings, session, body, plan=plan, workflow=workflow)
    found = await with_forced(session, found, forced=forced, benchmark=benchmark, restart_of=body.restart_of)
    builtin_pool(found)
    namespace = project_namespace(settings.temporal, found.ref.name)  # the run's project's (`_factory`: the factory's)
    client = await connect_temporal(state.temporal, namespace)  # after the checks: a refusal needs no Temporal
    pool = project_pool(found.ref.name, found.config)
    restart = body.restart_of is not None
    trigger = _route_trigger(scheduled=body.scheduled, plan=plan, restart=restart)
    found, pin = await _routed(settings, session, client, found, pool=pool, body=body, trigger=trigger)
    wf_type = workflow_type(found)
    picked = await start_pick(session, found.ref.name, wf_type, found.check.task.key, choice)
    bases = dry_bases(found, dry)
    # a person's start (Run now) releases the hold; a chat never does (`docs/spec/planning-sessions.md`, Starting)
    if not body.scheduled and not plan and found.check.task.needs_human and dry is None:
        await _release(settings, session, found)
    # pending until a start takes them: this one, or the next if it fails
    await run_instructions.add(session, found.ref.name, found.check.task.key, author, body.instructions)
    await session.commit()
    for _ in range(RESERVE_ATTEMPTS):
        run = await _reserve(
            session,
            found,
            wf_type,
            scheduled=body.scheduled,
            plan=plan,
            restart=restart,
            user=user,
            dry=dry,
            scores=scores_runs,
            benchmark=benchmark,
            run_id=run_id,
        )
        run_id = None  # a start Temporal refuses takes the next id
        given = [] if benchmark else await run_instructions.pending(session, run.project_id, run.task_key)
        wants_handoff = body.handoff and not found.scheduled and dry is None  # each scheduled or dry run is new work
        handoff, task_branch = await start_handoff(session, store, found, run, wanted=wants_handoff)
        draft = await latest_draft(session, run.project_id, run.task_key) if plan else None  # Resume planning
        link, started_by = run_link(settings, found.ref.name, run.id), StartedBy(run.started_by)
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
            task_branch=task_branch,
        ).model_copy(
            update={
                "instructions": [each.instruction for each in given],
                "opening_context": opening_context,
                "resume_message": RunInstruction(author=author, at=utcnow(), text=message) if message else None,
                "scores_runs": list(scores_runs or []),
                "starts_without_slot": restart,
                **picked,
            }
        )
        spec = dry_input(spec, bases, dry)
        try:
            queue = builtin_queue(found.ref.name) if found.built_in else workflow_queue(found.ref.name)
            await client.start_workflow(wf_type, spec, id=run.workflow_id, task_queue=queue, **pin)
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
    if dry is None:  # a dry run leaves a person's notifications alone: no real run of the task happened
        await run_created(session, run)  # the earlier runs' failures and usage waits no longer apply
    analytics_runs.run_started(session, run, pool)
    await session.commit()
    log.info("run_started", run_id=run.id, workflow_id=run.workflow_id, workflow_type=wf_type, handoff=handoff)
    return RunStarted(
        run_id=run.id,
        workflow_id=run.workflow_id,
        workflow_type=wf_type,
        project=found.ref.name,
    )
