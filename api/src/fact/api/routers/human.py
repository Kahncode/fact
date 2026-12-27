"""
The person in the loop, through Temporal: answer a gate, steer a run, read its live status, stop a run.

A gate is answered by an update, steering is a signal, the status a query, and a stop cancels the workflow; a forced
stop terminates it and does here what the workflow's stop handling would have done to the run and its task.

Add instruction sends `instruct` with the text, its author and the time; the workflow gives it to the agent session
that is running where its harness can, else to the next one, and its `status` says which (`steering`). A run of a fact
version before `INSTRUCT_SINCE` has no such handler and gets `steer`, the text alone.

Handlers are called by name from `fact.core.gates`; the API never imports `fact.sdk`.
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fact.api import analytics_runs, audit
from fact.api.auth import USER
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_gate, by_run
from fact.api.authors import author_of
from fact.api.deps import get_session
from fact.api.events import ChangeType, changed
from fact.api.scheduler import run_ended
from fact.api.stopped_run import FORCED, hold_and_stop
from fact.api.temporal import run_client
from fact.core.enums import RunStatus
from fact.core.gates import (
    ANSWER_GATE,
    INSTRUCT,
    INSTRUCT_SINCE,
    NOTE_MAX_CHARS,
    STATUS,
    STEER,
    STEER_MAX_CHARS,
    GateAnswer,
    GateDecision,
    SteeringInstruction,
    WorkflowStatus,
)
from fact.core.logging import get_logger
from fact.core.models import Project, Run
from fact.core.settings import Settings
from fact.core.version import parse_version
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.client import WorkflowHandle, WorkflowQueryFailedError, WorkflowUpdateFailedError
from temporalio.exceptions import FailureError
from temporalio.service import RPCError, RPCStatusCode

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]
# A query or update needs the workflow's worker; without one it would wait for Temporal's own deadline.
# Shorter than the CLI's HTTP timeout, so the person gets this answer rather than a timeout.
WORKER_TIMEOUT = timedelta(seconds=8)


class GateAnswerIn(BaseModel):
    decision: GateDecision
    note: str = Field(default="", max_length=NOTE_MAX_CHARS)
    data: dict[str, Any] = Field(default_factory=dict)  # what the gate asks for, such as onboarding's choices


class InstructionIn(BaseModel):
    text: str = Field(min_length=1, max_length=STEER_MAX_CHARS)


class StopIn(BaseModel):
    reason: str = Field(default="", max_length=NOTE_MAX_CHARS)
    force: bool = False  # terminate the workflow: no handoff note, no teardown


class Touched(BaseModel):
    run_id: str
    human_touches: int


class Stopped(Touched):
    hold_error: str = ""  # a forced stop: why the task's hold could not be applied; empty once it is


async def run_handle(request: Request, session: AsyncSession, run_id: str) -> tuple[Run, WorkflowHandle]:
    run = await session.get(Run, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {run_id}")
    client = await run_client(request.app.state.temporal, session, run)
    return run, client.get_workflow_handle(run.workflow_id)  # in its project's namespace


def no_worker(run: Run) -> HTTPException:
    """Return the 503 of a call no worker answered in time: the workflow may still get it."""
    detail = f"No worker answered for {run.workflow_id}: is the project's worker running?"
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail)


def rpc_error(run: Run, exc: RPCError) -> HTTPException:
    """Map a Temporal refusal: a finished or unknown workflow is a conflict, anything else is Temporal failing."""
    if exc.status == RPCStatusCode.DEADLINE_EXCEEDED:
        return no_worker(run)
    if exc.status == RPCStatusCode.NOT_FOUND:
        return HTTPException(status.HTTP_409_CONFLICT, f"Run {run.workflow_id} is not running in Temporal: {exc}")
    return HTTPException(status.HTTP_502_BAD_GATEWAY, f"Temporal refused the call for {run.workflow_id}: {exc}")


async def touch(session: AsyncSession, run: Run) -> Touched:
    """Count one human touch atomically: two answers at once must both count."""
    await session.execute(update(Run).where(Run.id == run.id).values(human_touches=Run.human_touches + 1))
    changed(session, ChangeType.RUN, [run.id], run.project_id)
    await session.commit()
    await session.refresh(run)
    return Touched(run_id=run.id, human_touches=run.human_touches)


async def send_answer(run: Run, handle: WorkflowHandle, answer: GateAnswer) -> None:
    """Answer the run's gate through its workflow; 409 with the workflow's message when that gate is not open."""
    try:
        await handle.execute_update(ANSWER_GATE, answer, rpc_timeout=WORKER_TIMEOUT)
    except WorkflowUpdateFailedError as exc:
        message = exc.cause.message if isinstance(exc.cause, FailureError) else str(exc)
        raise HTTPException(status.HTTP_409_CONFLICT, message) from exc
    except RPCError as exc:
        raise rpc_error(run, exc) from exc
    log.info("gate_answered", run_id=run.id, gate_id=answer.gate_id, decision=answer.decision)


@router.post("/runs/{run_id}/gates/{gate_id}", dependencies=[project("write", by_gate())])
async def answer_gate(run_id: str, gate_id: str, body: GateAnswerIn, request: Request, session: Session) -> Touched:
    """Answer an open gate; 409 with the workflow's message when that gate is not open."""
    run, handle = await run_handle(request, session, run_id)
    await send_answer(run, handle, GateAnswer(gate_id=gate_id, decision=body.decision, note=body.note, data=body.data))
    detail = {"gate_id": gate_id, "decision": body.decision, "note": body.note}
    await audit.record(session, request, "gate.answer", run.id, detail=detail)
    await analytics_runs.gate_answered(session, run, gate_id, body.decision, request.state.viewer.user_id)
    return await touch(session, run)


@router.post("/runs/{run_id}/instructions", dependencies=[project("write", by_run())])
async def steer(run_id: str, body: InstructionIn, request: Request, session: Session) -> Touched:
    """Send instructions to the run: its running agent session takes them where it can, else its next one."""
    run, handle = await run_handle(request, session, run_id)
    if not body.text.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Instructions are blank")
    try:
        if _instructs(run):
            author = await author_of(request, session)
            instruction = SteeringInstruction(text=body.text, author=author, at=datetime.now(UTC))
            await handle.signal(INSTRUCT, instruction)
        else:
            await handle.signal(STEER, body.text)
    except RPCError as exc:
        raise rpc_error(run, exc) from exc
    log.info("run_steered", run_id=run.id, chars=len(body.text))
    await audit.record(session, request, "run.instruct", run.id, detail={"text": body.text})
    return await touch(session, run)


def _instructs(run: Run) -> bool:
    """Whether the run's workflow takes `instruct`: its fact version is `INSTRUCT_SINCE` or later, or not known yet."""
    if not run.fact_version:  # not recorded yet: a run that just started, on the current version
        return True
    try:
        return parse_version(run.fact_version) >= parse_version(INSTRUCT_SINCE)
    except ValueError:
        return True


@router.get("/runs/{run_id}/status", dependencies=[project("read", by_run(), anonymous=True)])
async def live_status(run_id: str, request: Request, session: Session) -> WorkflowStatus:
    """Query the workflow's own view: current stage and attempt, the open gate, why it waits, outcomes so far."""
    run, handle = await run_handle(request, session, run_id)
    try:
        return await handle.query(STATUS, result_type=WorkflowStatus, rpc_timeout=WORKER_TIMEOUT)
    except WorkflowQueryFailedError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Status query failed for {run.workflow_id}: {exc}") from exc
    except RPCError as exc:
        raise rpc_error(run, exc) from exc


@router.post("/runs/{run_id}/stop", dependencies=[project("write", by_run())], status_code=status.HTTP_202_ACCEPTED)
async def stop(run_id: str, body: StopIn, request: Request, session: Session, background: BackgroundTasks) -> Stopped:
    """
    Cancel the run's workflow with a reason; it ends `stopped`, leaving a handoff note, its branch and its PRs.

    Accepted, not done: the run's own worker version handles the cancellation, and the run shows `stopped` once its
    note is written and its workspace is gone. Start the task again then.

    With `force`, the workflow is terminated instead, which needs no worker: the run is recorded `stopped` and the
    task held here, at once, with no handoff note and the workspace left on disk.
    """
    run, handle = await run_handle(request, session, run_id)
    if run.status == RunStatus.FINISHED:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Run {run.workflow_id} already ended {run.outcome}")
    await audit.record(session, request, "run.stop", run.id, detail={"reason": body.reason, "force": body.force})
    if body.force or run.waiting_start is not None:  # not started yet: it has no workflow to hear a cancel
        stopped = await force_stop(request.app.state.settings, session, run, handle, body.reason)
        project = await session.scalar(select(Project.name).where(Project.id == run.project_id))
        if project is not None:  # the run ended here: its pool's next task starts after the response
            background.add_task(run_ended, request.app.state, project, run.task_key)
        return stopped
    try:
        await handle.cancel(reason=body.reason)
    except RPCError as exc:
        raise rpc_error(run, exc) from exc
    log.info("run_stopped", run_id=run.id, reason=body.reason)
    return Stopped(**(await touch(session, run)).model_dump())


async def force_stop(settings: Settings, session: AsyncSession, run: Run, handle: WorkflowHandle, note: str) -> Stopped:
    """Terminate the workflow, hold its task as a stopped run does, then record the run `stopped` (reason `forced`)."""
    try:
        await handle.terminate(reason=note or FORCED)
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:  # already gone from Temporal (ended, terminated by hand): record it
            raise rpc_error(run, exc) from exc
        log.info("run_force_stop_not_in_temporal", run_id=run.id, error=str(exc))
    hold_error = await hold_and_stop(settings, session, run, datetime.now(UTC), note)
    log.info("run_stopped", run_id=run.id, reason=FORCED, note=note)
    touched = await touch(session, run)
    return Stopped(**touched.model_dump(), hold_error=hold_error)
