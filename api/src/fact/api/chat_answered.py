"""
Telling a chat's agent its person's answer once the turn that asked has ended (`docs/spec/chat-access.md`, How it asks).

A turn that waits for the answer hears it from its own call (`fact.api.chat_requests.wait_for`). Once the agent replied
after asking, nobody waits any more: the answer starts its next turn, at once while the session waits, behind the turn
that runs else (the `answered` action), or as the message that starts the next run of a chat whose run ended.

`tell_answered` runs at each reply too: a request answered between the agent's last look and its reply is told then.
`ChatRequest.told_at` is claimed first, so no answer is told twice.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from fact.api.auth.chat_acts import Words
from fact.api.auth.chat_scope import first_run
from fact.api.auth.chat_tokens import note_writer
from fact.api.authors import author_name
from fact.api.chat_rule import said_in_chat
from fact.api.chat_starts import ChatStart, Said
from fact.api.chat_states import read_statuses
from fact.api.temporal import run_client
from fact.core.access_models import User
from fact.core.chat_request_models import ChatRequest
from fact.core.conversation import AuthorType
from fact.core.conversation_models import TaskMessage
from fact.core.enums import ChatRequestLevel, ChatRequestState
from fact.core.gates import SEND_MESSAGE, SessionAck, SessionAction, SessionActionType, SessionState
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run
from fastapi import HTTPException, Request
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.exceptions import TemporalError

log = get_logger(__name__)

WORKER_TIMEOUT = timedelta(seconds=8)  # as a person's message to the session has (`fact.api.routers.human`)


def answer_text(row: ChatRequest, *, allow: bool) -> str:
    """Say the answer as the person's message to the agent."""
    words = Words.model_validate(row.words)
    what = words.ask.replace("{}", words.object.text if words.object is not None else "it")
    if not allow:
        return f"I denied this: {what}. Go on without it."
    if row.level == ChatRequestLevel.PROJECT:
        return f"I allowed this: {what}. Go on."
    return f"I allowed this: {what}. Make the very same call again: it goes through once."


async def _replied_since(session: AsyncSession, run: Run, at: datetime) -> bool:
    """Whether the agent, or fact, spoke in the chat since `at`: the turn that asked then has ended."""
    said = select(TaskMessage.id).where(
        TaskMessage.project_id == run.project_id,
        func.lower(TaskMessage.task_key) == run.task_key.lower(),
        TaskMessage.author_type != AuthorType.PERSON,
        TaskMessage.at > at,
        said_in_chat(),
    )
    return await session.scalar(said.limit(1)) is not None


async def start_next_run(
    request: Request, session: AsyncSession, run: Run, rows: Sequence[ChatRequest], *, allow: bool
) -> None:
    """
    Start the next run of a chat whose run ended, with the answer to `rows` as its message; refused as any message is.

    It commits first: no lock is held while the run starts.
    """
    await session.commit()
    project = await session.get_one(Project, run.project_id)
    key, text = run.task_key, "\n\n".join(answer_text(row, allow=allow) for row in rows)
    await ChatStart(request, session, project.name).go_on(key, Said(text))
    for held in (run, *rows):  # the start may have rolled back
        await session.refresh(held)


async def _waits(state: Any, session: AsyncSession, run: Run) -> bool:  # noqa: ANN401 - the app's state
    """Whether the run's session waits for the person: no turn of its agent runs."""
    status = (await read_statuses(state.temporal, session, [run])).get(run.id)
    return status is not None and status.session is not None and status.session.state == SessionState.WAITING


async def tell_answered(state: Any, run_id: str, *, replied: bool) -> None:  # noqa: ANN401 - the app's state
    """
    Tell the agent of the open run each answer its ended turn did not hear; a failure is logged, the answer stands.

    `replied`: it just replied, so the turn that asked has ended; else the conversation and the session say whether it has.
    """
    async with state.sessions() as session:
        run = await session.get(Run, run_id)
        if run is None:
            return
        query = (
            select(ChatRequest, User)
            .join(User, User.id == ChatRequest.user_id)
            .where(ChatRequest.told_at.is_(None), ChatRequest.answered_at.is_not(None))
            .where(ChatRequest.chat_run_id == await first_run(session, run))
            .order_by(ChatRequest.answered_at)
        )
        found = (await session.execute(query)).all()
        ended = bool(found) and (replied or await _waits(state, session, run))
        for row, person in found:
            if ended or await _replied_since(session, run, row.created_at):
                await _tell(state, session, run, row, person)


async def _tell(state: Any, session: AsyncSession, run: Run, row: ChatRequest, person: User) -> None:  # noqa: ANN401
    claim = update(ChatRequest).where(ChatRequest.id == row.id, ChatRequest.told_at.is_(None)).values(told_at=utcnow())
    claimed = await session.execute(claim.returning(ChatRequest.id))
    if claimed.first() is None:
        return
    await session.commit()
    action = SessionAction(
        action=SessionActionType.ANSWERED,
        text=answer_text(row, allow=row.state != ChatRequestState.DENIED),
        author=author_name(person),
        user_id=person.id,
    )
    await note_writer(state.sessions, run.id, person.id)  # its turn asks for their token
    try:
        client = await run_client(state.temporal, session, run)
        handle = client.get_workflow_handle(run.workflow_id)
        await handle.execute_update(SEND_MESSAGE, action, rpc_timeout=WORKER_TIMEOUT, result_type=SessionAck)
    except (TemporalError, HTTPException) as exc:
        await session.execute(update(ChatRequest).where(ChatRequest.id == row.id).values(told_at=None))
        await session.commit()
        log.warning("chat_answer_not_told", run_id=run.id, request_id=row.id, error=str(exc))
