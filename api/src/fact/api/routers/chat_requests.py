"""
A chat's requests to act (`docs/spec/chat-access.md`, How it asks; `fact.api.chat_requests`).

`GET /runs/{run_id}/chat/requests` lists what the chat of the run waits on its person for, and what its agent did.
`POST .../{request_id}` is Allow or Deny, its person's alone, and `PUT /runs/{run_id}/chat/allow-all` their Allow all
actions. `GET .../{request_id}/answer` is the agent's: it waits for the answer, 10 minutes in all over its calls.

No chat's token answers a request or turns Allow all actions on: both are never a chat's (`fact.api.auth.chat_acts`).
"""

from http import HTTPStatus
from typing import Annotated

from fact.api import audit
from fact.api.auth import USER
from fact.api.auth.chat_acts import ChatLevel, chat_act
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_run
from fact.api.chat_answered import start_next_run, tell_answered
from fact.api.chat_requests import (
    ChatAnswer,
    ChatRequestOut,
    ChatRequests,
    allow_all,
    answer,
    found_request,
    goes_on,
    requests_of,
    wait_for,
)
from fact.api.counted_runs import last_open_or_started
from fact.api.deps import get_session
from fact.api.lookups import run_or_404
from fact.core.enums import RunStatus
from fact.core.model_columns import utcnow
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]
WAIT_S = 50.0  # of one call: under what a proxy, or an agent's own command, gives up at
PERSONS = [project("write", by_run()), chat_act(ChatLevel.NEVER)]


class AnswerIn(BaseModel):
    allow: bool


class AllowAll(BaseModel):
    on: bool


@router.get("/runs/{run_id}/chat/requests", dependencies=[project("read", by_run(), anonymous=True)])
async def chat_requests(run_id: str, request: Request, session: Session) -> ChatRequests:
    """List what the chat's agent asks its person to allow, oldest first, and what it did or was denied."""
    return await requests_of(session, await run_or_404(session, run_id), request.state.viewer)


@router.get("/runs/{run_id}/chat/requests/{request_id}/answer", dependencies=[project("read", by_run())])
async def request_answer(
    run_id: str, request_id: str, request: Request, wait: Annotated[float, Query(ge=0, le=WAIT_S)] = WAIT_S
) -> ChatAnswer:
    """Wait for the person's answer to a request of the chat's agent, up to `wait` seconds and 10 minutes in all."""
    state = request.app.state
    return await wait_for(state.sessions, state.broker, (run_id, request_id), request.state.viewer.user_id, wait)


@router.post("/runs/{run_id}/chat/requests/{request_id}", dependencies=PERSONS)
async def answer_request(
    run_id: str, request_id: str, body: AnswerIn, request: Request, session: Session
) -> ChatRequestOut:
    """
    Allow or deny what the chat's agent asked: its person alone, once (409 when answered already).

    Allow lets the agent make that exact call once, or holds in the chat for an action easy to undo and for another
    project. A chat whose run ended starts its next one with the answer, refused as a message to it would be.
    """
    asked = await run_or_404(session, run_id)
    run = await last_open_or_started(session, asked.task_key, project_id=asked.project_id) or asked
    row = await found_request(session, asked, request_id, request.state.viewer.user_id)
    if not await goes_on(session, run):
        raise HTTPException(HTTPStatus.CONFLICT, "This chat has ended")
    resumes = run.status == RunStatus.FINISHED
    if resumes:  # first: refused, the request stays open for another try
        await start_next_run(request, session, run, row, allow=body.allow)
        row = await found_request(session, asked, request_id, request.state.viewer.user_id)
        row.told_at = utcnow()
    await answer(session, row, allow=body.allow)
    detail = {"request_id": row.id, "route": row.route, "level": row.level}
    await audit.record(session, request, "chat.allow" if body.allow else "chat.deny", row.run_id, detail=detail)
    await session.commit()
    state = request.app.state
    state.broker.touch(request_id)  # the agent that waits for it
    if not resumes:
        await tell_answered(state, run.id, replied=False)
    shown = await requests_of(session, asked, request.state.viewer)
    return next(each for each in shown.acts if each.id == request_id)


@router.put("/runs/{run_id}/chat/allow-all", dependencies=PERSONS)
async def set_allow_all(run_id: str, body: AllowAll, request: Request, session: Session) -> AllowAll:
    """Turn the person's Allow all actions in this chat on or off: admin actions and another project still ask."""
    user_id = request.state.viewer.user_id
    if user_id is None:
        raise HTTPException(HTTPStatus.CONFLICT, "Only a person allows a chat's actions")
    run = await run_or_404(session, run_id)
    await allow_all(session, run, user_id, on=body.on)
    await audit.record(session, request, "chat.allow_all", run.id, detail={"on": body.on})
    await session.commit()
    return body
