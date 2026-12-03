"""
An interactive step, for the UI: send, edit, commit, pause, abandon (apply, finish another step); the conversation.

The actions are the workflow's `send_message` update (`fact.core.gates.SessionAction`), accepted at once: the agent's
turn runs after the response, and the UI follows it through the session's state and the step's live transcript. A
person's message carries who sent it, from their sign-in. Each message joins the task's conversation, which the
workflow records through `record_message` (`PUT /runs/{id}/messages/{key}`, the `service` class).

Abandon is no update: it cancels the workflow with the reason `abandoned`, as Stop does, so it ends the session
whatever its step is doing (`08-planning.md`, Pause, abandon and continue).
"""

from datetime import UTC, datetime
from typing import Annotated, Any

from fact.api import audit
from fact.api.auth import SERVICE, USER
from fact.api.auth.authenticator import Caller
from fact.api.auth.policy import project, service
from fact.api.auth.resolvers import by_run
from fact.api.deps import get_session
from fact.api.planning_sessions import ABANDONED
from fact.api.routers.human import WORKER_TIMEOUT, Touched, rpc_error, run_handle, touch
from fact.core.conversation import AUTHOR_MAX_CHARS, MESSAGE_MAX_CHARS, AuthorType, MessageSource
from fact.core.conversation_models import TaskMessage
from fact.core.enums import RunStatus
from fact.core.gates import SEND_MESSAGE, STATUS, SessionAction, SessionActionType, SessionStatus, WorkflowStatus
from fact.core.logging import get_logger
from fact.core.models import Run
from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.client import WorkflowQueryFailedError, WorkflowUpdateFailedError
from temporalio.exceptions import FailureError
from temporalio.service import RPCError

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]
Key = Annotated[str, Path(max_length=100)]
LOCAL_AUTHOR = "you"  # a local sign-in names no one


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=MESSAGE_MAX_CHARS)


class OutputIn(BaseModel):
    output: dict[str, Any]  # the whole new output, as the step's output model takes it


class RecordedMessageIn(BaseModel):
    author_type: AuthorType
    author: str = Field(max_length=AUTHOR_MAX_CHARS)
    source: MessageSource
    body: str
    stage_id: str | None = Field(default=None, max_length=100)
    at: datetime


class MessageOut(BaseModel):
    """One message of a task's conversation, with its author and source."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    run_id: str
    stage_id: str | None
    author_type: AuthorType
    author: str
    source: MessageSource
    body: str
    at: datetime


def author_of(request: Request) -> str:
    """Name the signed-in person: their name, else their email; a local sign-in names no one."""
    caller: Caller | None = getattr(request.state, "caller", None)
    identity = caller.identity if caller is not None else None
    name = (identity.name or identity.email) if identity is not None else None
    return (name or LOCAL_AUTHOR)[:AUTHOR_MAX_CHARS]


async def _act(request: Request, session: AsyncSession, run_id: str, action: SessionAction) -> Run:
    """
    Take `action` on the run's session and return the run; the caller records it, then counts the touch.

    The caller records once the workflow took the action: the workflow may write through the API while it acts (the
    seeded API does), which an audit row flushed before would block on a single-writer database such as SQLite.
    """
    run, handle = await run_handle(request, session, run_id)
    try:
        await handle.execute_update(SEND_MESSAGE, action, rpc_timeout=WORKER_TIMEOUT)
    except WorkflowUpdateFailedError as exc:
        message = exc.cause.message if isinstance(exc.cause, FailureError) else str(exc)
        raise HTTPException(status.HTTP_409_CONFLICT, message) from exc
    except RPCError as exc:
        raise rpc_error(run, exc) from exc
    log.info("session_action", run_id=run.id, action=action.action, chars=len(action.text))
    return run


@router.post("/runs/{run_id}/session/messages", dependencies=[USER, project("write", by_run())])
async def send_message(run_id: str, body: MessageIn, request: Request, session: Session) -> Touched:
    """Send the agent a message; 409 with the workflow's reason when the step cannot take one now (it is thinking)."""
    if not body.text.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The message is blank")
    action = SessionAction(action=SessionActionType.SEND, text=body.text, author=author_of(request))
    run = await _act(request, session, run_id, action)
    await audit.record(session, request, "session.message", run.id, detail={"text": body.text})
    return await touch(session, run)


@router.put("/runs/{run_id}/session/output", dependencies=[USER, project("write", by_run())])
async def edit_output(run_id: str, body: OutputIn, request: Request, session: Session) -> Touched:
    """
    Replace the step's current output with the person's edit (a card edited in the planning view).

    Apply or the commit then writes the edited output, and the agent hears of it with the next message. 409 with the workflow's
    reason when the step cannot take it now (it is thinking) or the output does not match its model.
    """
    action = SessionAction(action=SessionActionType.EDIT, output=body.output, author=author_of(request))
    run = await _act(request, session, run_id, action)
    await audit.record(session, request, "session.edit", run.id)
    return await touch(session, run)


@router.post("/runs/{run_id}/session/apply", dependencies=[USER, project("write", by_run())])
async def apply(run_id: str, request: Request, session: Session) -> Touched:
    """Apply the session's current output (the workflow's apply callable); 409 when there is none to apply."""
    action = SessionAction(action=SessionActionType.APPLY, author=author_of(request))
    run = await _act(request, session, run_id, action)
    await audit.record(session, request, "session.apply", run.id)
    return await touch(session, run)


@router.post("/runs/{run_id}/session/commit", dependencies=[USER, project("write", by_run())])
async def commit(run_id: str, request: Request, session: Session) -> Touched:
    """
    Commit a planning session's plan: land its spec, write its tasks, end the run (`08-planning.md`, Proposal and commit).

    Accepted at once: the commit runs after the response, and its failure shows in the session's `commit_error`. 409
    with the workflow's reason while a turn runs, or when the planner's last answer did not say the plan is complete.
    """
    action = SessionAction(action=SessionActionType.COMMIT, author=author_of(request))
    run = await _act(request, session, run_id, action)
    await audit.record(session, request, "session.commit", run.id)
    return await touch(session, run)


@router.post("/runs/{run_id}/session/pause", dependencies=[USER, project("write", by_run())])
async def pause(run_id: str, request: Request, session: Session) -> Touched:
    """
    Pause the session: release its workspace and slot at once (the long wait) and leave the run open.

    The next message resumes it on a fresh workspace. 409 with the workflow's reason while a turn runs.
    """
    action = SessionAction(action=SessionActionType.PAUSE, author=author_of(request))
    run = await _act(request, session, run_id, action)
    await audit.record(session, request, "session.pause", run.id)
    return await touch(session, run)


@router.post("/runs/{run_id}/session/abandon", dependencies=[USER, project("write", by_run())])
async def abandon(run_id: str, request: Request, session: Session) -> Touched:
    """
    Abandon the session: stop the run with the reason `abandoned`, writing nothing.

    The conversation and the last stored `proposal` output stay, and a session task closes as dropped once the run
    ends; Plan on it later resumes the session. 409 once the run ended.
    """
    run, handle = await run_handle(request, session, run_id)
    if run.status == RunStatus.FINISHED:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Run {run.workflow_id} already ended {run.outcome}")
    await audit.record(session, request, "session.abandon", run.id)
    try:
        await handle.cancel(reason=ABANDONED)
    except RPCError as exc:
        raise rpc_error(run, exc) from exc
    log.info("session_abandoned", run_id=run.id)
    return await touch(session, run)


@router.post("/runs/{run_id}/session/finish", dependencies=[USER, project("write", by_run())])
async def finish(run_id: str, request: Request, session: Session) -> Touched:
    """End the interactive step: it returns its last output and the run goes on."""
    action = SessionAction(action=SessionActionType.FINISH, author=author_of(request))
    run = await _act(request, session, run_id, action)
    await audit.record(session, request, "session.finish", run.id)
    return await touch(session, run)


@router.get("/runs/{run_id}/session", dependencies=[USER, project("read", by_run())])
async def session_status(run_id: str, request: Request, session: Session) -> SessionStatus:
    """Read the interactive step's state (thinking, applying, waiting for you), last reply and output; 409 if none."""
    run, handle = await run_handle(request, session, run_id)
    try:
        live = await handle.query(STATUS, result_type=WorkflowStatus, rpc_timeout=WORKER_TIMEOUT)
    except WorkflowQueryFailedError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Status query failed for {run.workflow_id}: {exc}") from exc
    except RPCError as exc:
        raise rpc_error(run, exc) from exc
    if live.session is None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Run {run.workflow_id} is not in an interactive step")
    return live.session


@router.put("/runs/{run_id}/messages/{key}", dependencies=[SERVICE, service()])
async def record_message(run_id: str, key: Key, body: RecordedMessageIn, session: Session) -> MessageOut:
    """Add a message to the run's task's conversation, once per key: recording it again returns the first."""
    run = await session.get(Run, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {run_id}")
    row = await _message(session, run_id, key)
    if row is None:
        row = TaskMessage(project_id=run.project_id, task_key=run.task_key, run_id=run_id, key=key, **body.model_dump())
        session.add(row)
        try:
            await session.commit()
        except IntegrityError:  # the same message recorded at the same moment: the first one stands
            await session.rollback()
            row = await _message(session, run_id, key)
            if row is None:
                raise
    return _out(row)


@router.get("/runs/{run_id}/conversation", dependencies=[USER, project("read", by_run(), anonymous=True)])
async def conversation(run_id: str, session: Session) -> list[MessageOut]:
    """Read the run's task's whole conversation, across all its runs, oldest first."""
    run = await session.get(Run, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {run_id}")
    query = (
        select(TaskMessage)
        .where(TaskMessage.project_id == run.project_id, TaskMessage.task_key == run.task_key)
        .order_by(TaskMessage.at, TaskMessage.id)
    )
    return [_out(row) for row in (await session.scalars(query)).all()]


async def _message(session: AsyncSession, run_id: str, key: str) -> TaskMessage | None:
    return await session.scalar(select(TaskMessage).where(TaskMessage.run_id == run_id, TaskMessage.key == key))


def _out(row: TaskMessage) -> MessageOut:
    out = MessageOut.model_validate(row)
    at = out.at if out.at.tzinfo else out.at.replace(tzinfo=UTC)  # SQLite drops the zone; fact writes UTC only
    return out.model_copy(update={"at": at.astimezone(UTC)})
