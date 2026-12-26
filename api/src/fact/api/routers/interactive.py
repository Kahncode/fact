"""
An interactive step, for the UI: send, edit, commit, pause (apply, finish another step); the conversation.

The actions are the workflow's `send_message` update (`fact.core.gates.SessionAction`), accepted at once: the agent's
turn runs after the response (a message sent while a turn runs is queued as the next turn's, and Cancel drops it), and the UI follows it through the session's state and the step's live transcript. A
person's message carries who sent it, from their sign-in. Each message joins the task's conversation, which the
workflow records through `record_message` (`PUT /runs/{id}/messages/{key}`, `runner(run)`: a run token of that run).

Discard, which ends a planning session and deletes its draft, is a task's route (`fact.api.routers.planning_drafts`).
"""

from datetime import UTC, datetime
from typing import Annotated, Any

from fact.api import analytics_tasks, audit
from fact.api.auth import RUNNER, USER
from fact.api.auth.policy import project, runner
from fact.api.auth.resolvers import by_run
from fact.api.auth.scope import require_run_pool
from fact.api.authors import author_of
from fact.api.deps import get_session
from fact.api.events import ChangeType, changed
from fact.api.notification_resolve import message_recorded
from fact.api.push.delivery import deliver_soon
from fact.api.question_answers import Answers, message_text
from fact.api.routers.human import WORKER_TIMEOUT, Touched, no_worker, rpc_error, run_handle, touch
from fact.api.session_phase import with_agent_phase
from fact.core.chat_questions import ChatQuestion, QuestionAnswer
from fact.core.conversation import AUTHOR_MAX_CHARS, MESSAGE_MAX_CHARS, AuthorType, MessageSource
from fact.core.conversation_models import TaskMessage
from fact.core.gates import (
    SEND_MESSAGE,
    STATUS,
    SessionAck,
    SessionAction,
    SessionActionType,
    SessionStatus,
    WorkflowStatus,
)
from fact.core.logging import get_logger
from fact.core.models import Run
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.client import (
    WorkflowQueryFailedError,
    WorkflowUpdateFailedError,
    WorkflowUpdateRPCTimeoutOrCancelledError,
)
from temporalio.exceptions import FailureError
from temporalio.service import RPCError

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]
Key = Annotated[str, Path(max_length=100)]


class MessageIn(BaseModel):
    text: str = Field(default="", max_length=MESSAGE_MAX_CHARS)  # blank only with `answers`
    answers: Answers
    # the composer's pick among the step's choices, from this message's turn on; None: the chat's current one
    choice: str | None = Field(default=None, max_length=100)


class OutputIn(BaseModel):
    output: dict[str, Any]  # the whole new output, as the step's output model takes it


class RecordedMessageIn(BaseModel):
    author_type: AuthorType
    author: str = Field(max_length=AUTHOR_MAX_CHARS)
    source: MessageSource
    body: str
    stage_id: str | None = Field(default=None, max_length=100)
    questions: list[ChatQuestion] = Field(default_factory=list)
    answers: list[QuestionAnswer] = Field(default_factory=list)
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
    questions: list[ChatQuestion]  # what the agent asks with this reply
    answers: list[QuestionAnswer]  # a person's, each to its question; `body` says them too
    at: datetime


class Sent(Touched):
    """A message taken: at once, or `queued` behind the running turn (`replaced`: instead of the one queued before)."""

    queued: bool = False
    replaced: bool = False


async def act(request: Request, session: AsyncSession, run_id: str, action: SessionAction) -> tuple[Run, SessionAck]:
    """
    Take `action` on the run's session; return the run and what the workflow said. The caller records it, then counts.

    The caller records once the workflow took the action: the workflow may write through the API while it acts (the
    seeded API does), which an audit row flushed before would block on a single-writer database such as SQLite.
    """
    run, handle = await run_handle(request, session, run_id)
    try:
        ack = await handle.execute_update(SEND_MESSAGE, action, rpc_timeout=WORKER_TIMEOUT, result_type=SessionAck)
    except WorkflowUpdateFailedError as exc:
        message = exc.cause.message if isinstance(exc.cause, FailureError) else str(exc)
        raise HTTPException(status.HTTP_409_CONFLICT, message) from exc
    except WorkflowUpdateRPCTimeoutOrCancelledError as exc:  # no `RPCError`: how the client says an update timed out
        raise no_worker(run) from exc
    except RPCError as exc:
        raise rpc_error(run, exc) from exc
    log.info("session_action", run_id=run.id, action=action.action, chars=len(action.text))
    return run, ack or SessionAck()  # an older workflow answers nothing


@router.post("/runs/{run_id}/session/messages", dependencies=[USER, project("write", by_run())])
async def send_message(run_id: str, body: MessageIn, request: Request, session: Session) -> Sent:
    """
    Send the agent a message; while a turn runs it is queued as the next one's (`queued`, one at most: `replaced`).

    409 with the workflow's reason when the step cannot take one now (an Apply or a commit runs), or its pick (`choice`)
    is refused: unknown, on another harness than the chat's, or missing a secret on the runner. `answers` instead of a
    text answers what the agent asked (`fact.api.question_answers`).
    """
    text = message_text(body.text, body.answers)
    if not text.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The message is blank")
    author = await author_of(request, session)
    action = SessionAction(
        action=SessionActionType.SEND, text=text, author=author, choice=body.choice, answers=body.answers
    )
    run, ack = await act(request, session, run_id, action)
    await audit.record(session, request, "session.message", run.id, detail={"text": text, "queued": ack.queued})
    await analytics_tasks.chat_message_sent(session, run, request.state.viewer.user_id)
    touched = await touch(session, run)
    return Sent(**touched.model_dump(), queued=ack.queued, replaced=ack.replaced)


@router.post("/runs/{run_id}/session/cancel", dependencies=[USER, project("write", by_run())])
async def cancel_queued(run_id: str, request: Request, session: Session) -> Touched:
    """Drop the message queued behind the running turn: it never runs. 409 when none is queued."""
    action = SessionAction(action=SessionActionType.CANCEL, author=await author_of(request, session))
    run, _ = await act(request, session, run_id, action)
    await audit.record(session, request, "session.cancel", run.id)
    return await touch(session, run)


@router.put("/runs/{run_id}/session/output", dependencies=[USER, project("write", by_run())])
async def edit_output(run_id: str, body: OutputIn, request: Request, session: Session) -> Touched:
    """
    Replace the step's current output with the person's edit (a card edited in the planning view).

    Apply or the commit then writes the edited output, and the agent hears of it with the next message. 409 with the workflow's
    reason when the step cannot take it now (it is thinking) or the output does not match its model.
    """
    action = SessionAction(action=SessionActionType.EDIT, output=body.output, author=await author_of(request, session))
    run, _ = await act(request, session, run_id, action)
    await audit.record(session, request, "session.edit", run.id)
    return await touch(session, run)


@router.post("/runs/{run_id}/session/apply", dependencies=[USER, project("write", by_run())])
async def apply(run_id: str, request: Request, session: Session) -> Touched:
    """Apply the session's current output (the workflow's apply callable); 409 when there is none to apply."""
    action = SessionAction(action=SessionActionType.APPLY, author=await author_of(request, session))
    run, _ = await act(request, session, run_id, action)
    await audit.record(session, request, "session.apply", run.id)
    return await touch(session, run)


@router.post("/runs/{run_id}/session/commit", dependencies=[USER, project("write", by_run())])
async def commit(run_id: str, request: Request, session: Session) -> Touched:
    """
    Commit a planning session's plan: land its spec, write its tasks, end the run (`planning-sessions.md`, Proposal and commit).

    Accepted at once: the commit runs after the response, and its failure shows in the session's `commit_error`. 409
    with the workflow's reason while a turn runs, or when the planner's last answer did not say the plan is complete.
    """
    action = SessionAction(action=SessionActionType.COMMIT, author=await author_of(request, session))
    run, _ = await act(request, session, run_id, action)
    await audit.record(session, request, "session.commit", run.id)
    await analytics_tasks.plan_committed(session, run, request.state.viewer.user_id)
    return await touch(session, run)


@router.post("/runs/{run_id}/session/pause", dependencies=[USER, project("write", by_run())])
async def pause(run_id: str, request: Request, session: Session) -> Touched:
    """
    Pause the session: a planning session's run ends `stopped` at once, keeping its draft (a message resumes it).

    Any other interactive step releases its workspace and slot (the long wait). 409 with the workflow's reason while a
    turn runs.
    """
    action = SessionAction(action=SessionActionType.PAUSE, author=await author_of(request, session))
    run, _ = await act(request, session, run_id, action)
    await audit.record(session, request, "session.pause", run.id)
    return await touch(session, run)


@router.post("/runs/{run_id}/session/finish", dependencies=[USER, project("write", by_run())])
async def finish(run_id: str, request: Request, session: Session) -> Touched:
    """End the interactive step: it returns its last output and the run goes on."""
    action = SessionAction(action=SessionActionType.FINISH, author=await author_of(request, session))
    run, _ = await act(request, session, run_id, action)
    await audit.record(session, request, "session.finish", run.id)
    return await touch(session, run)


@router.get("/runs/{run_id}/session", dependencies=[USER, project("read", by_run(), anonymous=True)])
async def session_status(run_id: str, request: Request, session: Session) -> SessionStatus:
    """
    Read the interactive step's state (thinking, applying, waiting for you), last reply and output; 409 if none.

    While a turn runs, its `phase` says where it is, the agent step's own once it runs (`fact.api.session_phase`).
    """
    run, handle = await run_handle(request, session, run_id)
    try:
        live = await handle.query(STATUS, result_type=WorkflowStatus, rpc_timeout=WORKER_TIMEOUT)
    except WorkflowQueryFailedError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Status query failed for {run.workflow_id}: {exc}") from exc
    except RPCError as exc:
        raise rpc_error(run, exc) from exc
    if live.session is None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Run {run.workflow_id} is not in an interactive step")
    return await with_agent_phase(handle, live.session, WORKER_TIMEOUT)


@router.put("/runs/{run_id}/messages/{key}", dependencies=[RUNNER, runner(run=True)])
async def record_message(  # noqa: PLR0913 - the route's parameters
    run_id: str, key: Key, body: RecordedMessageIn, *, request: Request, session: Session, background: BackgroundTasks
) -> MessageOut:
    """
    Add a message to the run's task's conversation, once per key: recording it again returns the first.

    A new message is its run's change hint on `/stream`: the conversation is read again (no hint otherwise reaches it
    once the session waits). It is on the devices of who wrote in the chat at once (`fact.api.push`).
    """
    run = await session.get(Run, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {run_id}")
    await require_run_pool(request, session, run)
    row = await _message(session, run_id, key)
    if row is None:
        row = TaskMessage(project_id=run.project_id, task_key=run.task_key, run_id=run_id, key=key, **body.model_dump())
        session.add(row)
        try:
            await session.flush()  # before any other query; no savepoint: its release would publish the hints early
        except IntegrityError:  # the same message recorded at the same moment: the first one stands
            await session.rollback()
            row = await _message(session, run_id, key)
            if row is None:
                raise
            return _out(row)
        changed(session, ChangeType.RUN, [run_id], run.project_id)  # the page showing its conversation reads it again
        await message_recorded(session, run.task_key)  # someone wrote in the chat: its `chat_open` no longer applies
        await session.commit()
        background.add_task(deliver_soon, request.app.state)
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
