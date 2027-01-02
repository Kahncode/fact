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
from fact.api.chat_grants import allow_all, allow_covered, answer, covered_by_all, covered_by_answer
from fact.api.chat_requests import (
    ChatAnswer,
    ChatRequestOut,
    ChatRequests,
    found_request,
    goes_on,
    requests_of,
    wait_for,
)
from fact.api.counted_runs import last_open_or_started
from fact.api.deps import get_session
from fact.api.lookups import run_or_404
from fact.core.chat_request_models import ChatRequest
from fact.core.enums import RunStatus
from fact.core.model_columns import utcnow
from fact.core.models import Run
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


def _heard(rows: list[ChatRequest], told: list[ChatRequest]) -> None:
    """Note that the message which started the chat's next run said the answer to `told`."""
    ids = {row.id for row in told}
    for row in rows:
        if row.id in ids:
            row.told_at = utcnow()


async def _tell(request: Request, run: Run, rows: list[ChatRequest], *, resumed: bool) -> None:
    """Wake the agent that waits for the answer to `rows`; one whose turn ended is told by its next."""
    for row in rows:
        request.app.state.broker.touch(row.id)
    if rows and not resumed:
        await tell_answered(request.app.state, run.id, replied=False)


@router.post("/runs/{run_id}/chat/requests/{request_id}", dependencies=PERSONS)
async def answer_request(
    run_id: str, request_id: str, body: AnswerIn, request: Request, session: Session
) -> ChatRequestOut:
    """
    Allow or deny what the chat's agent asked: its person alone, once (409 when answered already).

    Allow lets the agent make that exact call once, or holds in the chat for an action easy to undo and for another
    project, with the requests already open that it covers. A chat whose run ended starts its next one with the answer, refused as a message to it would be.
    """
    asked = await run_or_404(session, run_id)
    run = await last_open_or_started(session, asked.task_key, project_id=asked.project_id) or asked
    row = await found_request(session, asked, request_id, request.state.viewer.user_id)
    if not await goes_on(session, run):
        raise HTTPException(HTTPStatus.CONFLICT, "This chat has ended")
    resumes, told = run.status == RunStatus.FINISHED, []
    if resumes:  # first: refused, the request stays open for another try
        told = [row, *(await covered_by_answer(session, row) if body.allow else [])]
        await start_next_run(request, session, run, told, allow=body.allow)
        await session.refresh(asked)  # as `run` and `told`: the start may have rolled back
        row = await found_request(session, asked, request_id, request.state.viewer.user_id)
    rows = await answer(session, row, allow=body.allow)
    _heard(rows, told)
    detail = {"request_id": row.id, "route": row.route, "level": row.level}
    await audit.record(session, request, "chat.allow" if body.allow else "chat.deny", row.run_id, detail=detail)
    await session.commit()
    await _tell(request, run, rows, resumed=resumes)
    shown = await requests_of(session, asked, request.state.viewer)
    return next(each for each in shown.acts if each.id == request_id)


@router.put("/runs/{run_id}/chat/allow-all", dependencies=PERSONS)
async def set_allow_all(run_id: str, body: AllowAll, request: Request, session: Session) -> AllowAll:
    """
    Turn the person's Allow all actions in this chat on or off: admin actions and another project still ask.

    On, it also allows their requests already open that it covers. In a chat whose run ended, that starts its next one,
    as answering them does: refused, it stays off.
    """
    user_id = request.state.viewer.user_id
    if user_id is None:
        raise HTTPException(HTTPStatus.CONFLICT, "Only a person allows a chat's actions")
    asked = await run_or_404(session, run_id)
    run = await last_open_or_started(session, asked.task_key, project_id=asked.project_id) or asked
    covers, resumes, told = body.on and await goes_on(session, run), run.status == RunStatus.FINISHED, []
    if covers and resumes and (told := await covered_by_all(session, asked, user_id)):
        await start_next_run(request, session, run, told, allow=True)
        await session.refresh(asked)
    rows = await allow_covered(session, asked, user_id) if covers else []
    _heard(rows, told)
    await allow_all(session, asked, user_id, on=body.on)
    await audit.record(session, request, "chat.allow_all", asked.id, detail={"on": body.on})
    await session.commit()
    await _tell(request, run, rows, resumed=resumes)
    return body
