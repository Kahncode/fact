"""
The person in the loop, through Temporal: answer a gate, steer a run, read its live status, stop a run.

A gate is answered by an update, steering is a signal, the status a query, and a stop cancels the workflow; a forced
stop terminates it and does what the workflow's stop handling would have done to the run and its task
(`fact.api.stopped_run`). The gate of a run that failed is answered for its task's next run
(`fact.api.routers.failed_gates`).

Add instruction sends `instruct` with the text, its author and the time; the workflow gives it to the agent session
that is running where its harness can, else to the next one, and its `status` says which (`steering`).

Handlers are called by name from `fact.core.gates`; the API never imports `fact.sdk`.
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fact.api import analytics_runs, audit
from fact.api.auth import USER
from fact.api.auth import chat_words as words
from fact.api.auth.chat_acts import ChatLevel, chat_act
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_gate, by_run
from fact.api.authors import author_of
from fact.api.deps import get_session
from fact.api.gate_chats import find_gate
from fact.api.human_touches import Touched, touch
from fact.api.lookups import run_or_404
from fact.api.routers.failed_gates import answer_failed_gate
from fact.api.scheduler import run_ended
from fact.api.stopped_run import Stopped, force_stop
from fact.api.temporal import no_worker, rpc_error, run_client
from fact.core.enums import RunOutcome, RunStatus
from fact.core.gates import (
    ANSWER_GATE,
    INSTRUCT,
    NOTE_MAX_CHARS,
    STATUS,
    STEER_MAX_CHARS,
    GateAnswer,
    GateDecision,
    SteeringInstruction,
    WorkflowStatus,
)
from fact.core.logging import get_logger
from fact.core.models import Project, Run
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.client import (
    WorkflowHandle,
    WorkflowQueryFailedError,
    WorkflowUpdateFailedError,
    WorkflowUpdateRPCTimeoutOrCancelledError,
)
from temporalio.exceptions import FailureError
from temporalio.service import RPCError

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


async def run_handle(request: Request, session: AsyncSession, run_id: str) -> tuple[Run, WorkflowHandle]:
    run = await run_or_404(session, run_id)
    client = await run_client(request.app.state.temporal, session, run)
    return run, client.get_workflow_handle(run.workflow_id)  # in its project's namespace


async def send_answer(run: Run, handle: WorkflowHandle, answer: GateAnswer) -> None:
    """Answer the run's gate through its workflow; 409 with the workflow's message when that gate is not open."""
    try:
        await handle.execute_update(ANSWER_GATE, answer, rpc_timeout=WORKER_TIMEOUT)
    except WorkflowUpdateFailedError as exc:
        message = exc.cause.message if isinstance(exc.cause, FailureError) else str(exc)
        raise HTTPException(status.HTTP_409_CONFLICT, message) from exc
    except WorkflowUpdateRPCTimeoutOrCancelledError as exc:  # no `RPCError`: how the client says an update timed out
        raise no_worker(run) from exc
    except RPCError as exc:
        raise rpc_error(run, exc) from exc
    log.info("gate_answered", run_id=run.id, gate_id=answer.gate_id, decision=answer.decision)


@router.post(
    "/runs/{run_id}/gates/{gate_id}",
    dependencies=[project("write", by_gate()), chat_act(ChatLevel.CONSEQUENCES, words.answer_gate, own=True)],
)
async def answer_gate(  # noqa: PLR0913, PLR0917 - the route's parameters
    run_id: str, gate_id: str, body: GateAnswerIn, request: Request, session: Session, background: BackgroundTasks
) -> Touched:
    """Answer an open gate, of a run going or one that failed; 409, saying why, when that gate is not open."""
    answer = GateAnswer(gate_id=gate_id, decision=body.decision, note=body.note, data=body.data)
    run = await run_or_404(session, run_id)
    if run.status == RunStatus.FINISHED and run.outcome == RunOutcome.FAILED:
        gate = await find_gate(session, run_id, gate_id)
        await answer_failed_gate(request, session, background, gate, answer, await author_of(request, session))
    else:
        run, handle = await run_handle(request, session, run_id)
        await send_answer(run, handle, answer)
    detail = {"gate_id": gate_id, "decision": body.decision, "note": body.note}
    await audit.record(session, request, "gate.answer", run.id, detail=detail)
    await analytics_runs.gate_answered(session, run, gate_id, body.decision, request.state.viewer.user_id)
    return await touch(session, run)


@router.post(
    "/runs/{run_id}/instructions",
    dependencies=[
        project("write", by_run()),
        chat_act(
            ChatLevel.CONSEQUENCES,
            words.says("Send instructions to the run of {}", "Sent instructions to the run of {}", words.WRITTEN),
            own=True,
        ),
    ],
)
async def steer(run_id: str, body: InstructionIn, request: Request, session: Session) -> Touched:
    """Send instructions to the run: its running agent session takes them where it can, else its next one."""
    run, handle = await run_handle(request, session, run_id)
    if not body.text.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Instructions are blank")
    author = await author_of(request, session)
    instruction = SteeringInstruction(text=body.text, author=author, at=datetime.now(UTC))
    try:
        await handle.signal(INSTRUCT, instruction)
    except RPCError as exc:
        raise rpc_error(run, exc) from exc
    log.info("run_steered", run_id=run.id, chars=len(body.text))
    await audit.record(session, request, "run.instruct", run.id, detail={"text": body.text})
    return await touch(session, run)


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


@router.post(
    "/runs/{run_id}/stop",
    dependencies=[project("write", by_run()), chat_act(ChatLevel.CONSEQUENCES, words.stop_run, own=True)],
    status_code=status.HTTP_202_ACCEPTED,
)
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
