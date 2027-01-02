"""
An interactive step, for the UI: send, edit, commit, pause (apply, finish another step).

The actions are the workflow's `send_message` update (`fact.core.gates.SessionAction`), accepted at once: the agent's
turn runs after the response (a message sent while a turn runs is queued as the next turn's, and Cancel drops it), and the UI follows it through the session's state and the step's live transcript. A
person's message carries who sent it, from their sign-in. Each message joins the task's conversation
(`fact.api.routers.conversation`).

Discard and End chat, which end a planning session without a commit, are a task's routes (`fact.api.routers.planning_drafts`).
"""

from typing import Annotated, Any

from fact.api import analytics_tasks, audit
from fact.api.auth import USER
from fact.api.auth import chat_words as words
from fact.api.auth.chat_acts import ChatLevel, chat_act
from fact.api.auth.chat_tokens import note_writer
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_run
from fact.api.authors import author_of
from fact.api.chat_uploads import FileIds, sending, store_with_run
from fact.api.deps import get_session
from fact.api.human_touches import Touched, touch
from fact.api.lookups import run_or_404
from fact.api.question_answers import Answers, message_text, refuse_blank
from fact.api.routers.human import WORKER_TIMEOUT, run_handle
from fact.api.session_phase import with_agent_phase
from fact.api.temporal import no_worker, rpc_error
from fact.core.conversation import MESSAGE_MAX_CHARS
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
from fact.core.models import Project, Run
from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
from fastapi.params import Depends as DependsParam
from pydantic import BaseModel, Field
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
router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]
Key = Annotated[str, Path(max_length=100)]


class MessageIn(BaseModel):
    text: str = Field(default="", max_length=MESSAGE_MAX_CHARS)  # blank only with `answers` or `files`
    answers: Answers
    files: FileIds
    # the composer's pick among the step's choices, from this message's turn on; None: the chat's current one
    choice: str | None = Field(default=None, max_length=100)


class OutputIn(BaseModel):
    output: dict[str, Any]  # the whole new output, as the step's output model takes it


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
    if (user_id := request.state.viewer.user_id) is not None:
        action = action.model_copy(update={"user_id": user_id})
        if action.action == SessionActionType.SEND:  # its turn asks for their token (`fact.api.auth.chat_tokens`)
            await note_writer(request.app.state.sessions, run.id, user_id)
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
    return run, ack


def _own(ask: str, done: str, detail: str) -> DependsParam:
    """Declare an action on a chat: a chat's agent asks each time, and never takes it on its own chat."""
    return chat_act(ChatLevel.CONSEQUENCES, words.says(ask, done, detail), own=True)


@router.post(
    "/runs/{run_id}/session/messages",
    dependencies=[
        USER,
        project("write", by_run()),
        _own("Write in the chat of {}", "Wrote in the chat of {}", words.WRITTEN),
    ],
)
async def send_message(run_id: str, body: MessageIn, request: Request, session: Session) -> Sent:
    """
    Send the agent a message; while a turn runs it is queued as the next one's (`queued`, one at most: `replaced`).

    409 with the workflow's reason when the step cannot take one now (an Apply or a commit runs), or its pick (`choice`)
    is refused: unknown, on another harness than the chat's, or missing a secret on the runner. `answers` instead of a
    text answers what the agent asked (`fact.api.question_answers`). `files` are uploads of the sender's
    (`fact.api.chat_uploads`), 422 for one it cannot send.
    """
    text = message_text(body.text, body.answers)
    refuse_blank(text, body.files)
    author = await author_of(request, session)
    owner = await session.get_one(Project, (await run_or_404(session, run_id)).project_id)
    async with sending(request, session, owner.name, body.files) as files:
        await store_with_run(request.app.state.artifacts, run_id, files)
        action = SessionAction(
            action=SessionActionType.SEND,
            text=text,
            author=author,
            choice=body.choice,
            answers=body.answers,
            files=files,
        )
        run, ack = await act(request, session, run_id, action)
    detail = {"text": text, "queued": ack.queued, "files": [each.name for each in files]}
    await audit.record(session, request, "session.message", run.id, detail=detail)
    await analytics_tasks.chat_message_sent(session, run, request.state.viewer.user_id)
    touched = await touch(session, run)
    return Sent(**touched.model_dump(), queued=ack.queued, replaced=ack.replaced)


@router.post(
    "/runs/{run_id}/session/cancel",
    dependencies=[
        USER,
        project("write", by_run()),
        _own("Cancel the message queued in the chat of {}", "Canceled the message queued in the chat of {}", ""),
    ],
)
async def cancel_queued(run_id: str, request: Request, session: Session) -> Touched:
    """Drop the message queued behind the running turn: it never runs. 409 when none is queued."""
    action = SessionAction(action=SessionActionType.CANCEL, author=await author_of(request, session))
    run, _ = await act(request, session, run_id, action)
    await audit.record(session, request, "session.cancel", run.id)
    return await touch(session, run)


@router.put(
    "/runs/{run_id}/session/output",
    dependencies=[
        USER,
        project("write", by_run()),
        _own("Edit the plan of the chat of {}", "Edited the plan of the chat of {}", words.WRITTEN),
    ],
)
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


@router.post(
    "/runs/{run_id}/session/apply",
    dependencies=[
        USER,
        project("write", by_run()),
        _own("Apply the output of {}", "Applied the output of {}", ""),
    ],
)
async def apply(run_id: str, request: Request, session: Session) -> Touched:
    """Apply the session's current output (the workflow's apply callable); 409 when there is none to apply."""
    action = SessionAction(action=SessionActionType.APPLY, author=await author_of(request, session))
    run, _ = await act(request, session, run_id, action)
    await audit.record(session, request, "session.apply", run.id)
    return await touch(session, run)


@router.post(
    "/runs/{run_id}/session/commit",
    dependencies=[
        USER,
        project("write", by_run()),
        _own(
            "Commit the plan of the chat of {}",
            "Committed the plan of the chat of {}",
            "The spec lands and the tasks are written.",
        ),
    ],
)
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


@router.post(
    "/runs/{run_id}/session/pause",
    dependencies=[
        USER,
        project("write", by_run()),
        _own("Pause the chat of {}", "Paused the chat of {}", ""),
    ],
)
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


@router.post(
    "/runs/{run_id}/session/finish",
    dependencies=[
        USER,
        project("write", by_run()),
        _own("End the conversation of {}", "Ended the conversation of {}", "The run goes on with the last output."),
    ],
)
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
    handle, live = await live_session(request, session, run_id)
    return await with_agent_phase(handle, live, WORKER_TIMEOUT)


async def live_session(request: Request, session: AsyncSession, run_id: str) -> tuple[WorkflowHandle, SessionStatus]:
    """Ask the run's workflow for its interactive step's state; 409 when it is in none."""
    run, handle = await run_handle(request, session, run_id)
    try:
        live = await handle.query(STATUS, result_type=WorkflowStatus, rpc_timeout=WORKER_TIMEOUT)
    except WorkflowQueryFailedError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Status query failed for {run.workflow_id}: {exc}") from exc
    except RPCError as exc:
        raise rpc_error(run, exc) from exc
    if live.session is None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Run {run.workflow_id} is not in an interactive step")
    return handle, live.session
