"""
What a chat's agent asked its person and did in fact, as the chat shows it, and the person's answer (`docs/spec/chat-access.md`).

`requests_of` gives the open requests, oldest first, and what was done, allowed or denied, for the conversation's rows.
A reader who may not read the project an action is about is told only that it is in another project.

`answer` records Allow or Deny, by its person alone. The agent hears of it one way only (`ChatRequest.told_at`): the
turn that asked is waiting (`wait_for`), or it ended, and the answer starts the next one (`fact.api.chat_answered`).

`end_act` records how a call let through ended, and its audit entry when the route wrote none of its own.
"""

import asyncio
from collections.abc import Iterable
from datetime import datetime, timedelta
from http import HTTPStatus
from typing import Literal

from fact.api import audit
from fact.api.auth.access import Action, ChatActed, Viewer, can
from fact.api.auth.chat_acts import Thing, Words
from fact.api.auth.chat_gate import finish
from fact.api.auth.chat_scope import first_run
from fact.api.authors import author_name
from fact.api.chat_rule import same_task
from fact.api.events import Broker, ChangeType, changed
from fact.api.planning_sessions import proposal_settled
from fact.core.access_models import User
from fact.core.chat_request_models import ChatGrant, ChatRequest
from fact.core.enums import ChatAllowance, ChatRequestLevel, ChatRequestState, RunOutcome, RunStatus
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run
from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import ColumnElement, delete, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

WAIT_ALL = timedelta(minutes=10)  # how long an agent waits for one answer, over all its calls
RECHECK_S = 5.0  # a wait looks again at least this often, should its wake be lost
HIDDEN = Words(ask="Act in another project", done="Acted in another project")


class ChatRequestOut(BaseModel):
    """One request of a chat's agent, or what it did, in fact's own words."""

    id: str
    run_id: str
    at: datetime  # when it was asked; once answered or done, when that was
    level: ChatRequestLevel
    state: Literal["open", "allowed", "denied", "done", "failed"]
    allowed_by: ChatAllowance | None
    ask: str  # what will happen, `{}` where `object` goes: "Stop the run of {}"
    done: str  # the same once it happened: "Stopped the run of {}"
    object: Thing | None
    detail: str  # what the person weighs, under it
    person: str  # who it acts as, and who alone answers
    mine: bool  # the reader is that person


class ChatRequests(BaseModel):
    allow_all: bool  # the reader turned Allow all actions on in this chat
    asks: list[ChatRequestOut]  # open, oldest first
    acts: list[ChatRequestOut]  # answered or done, oldest first


class ChatAnswer(BaseModel):
    """What the agent hears of its request."""

    state: Literal["open", "allowed", "denied"]
    waits: bool  # still open, and another call may wait on; false once the 10 minutes are over
    say: str


def _out(row: ChatRequest, person: User, viewer: Viewer, *, hidden: bool) -> ChatRequestOut:
    words = HIDDEN if hidden else Words.model_validate(row.words)
    state = "allowed" if row.state == ChatRequestState.ACTING else row.state
    return ChatRequestOut(
        id=row.id,
        run_id=row.run_id,
        at=row.ended_at or row.answered_at or row.created_at,
        level=ChatRequestLevel(row.level),
        state=state,  # ty: ignore[invalid-argument-type] - `ChatRequestState`'s values, `acting` aside
        allowed_by=ChatAllowance(row.allowed_by) if row.allowed_by else None,
        ask=words.ask,
        done=words.done,
        object=words.object,
        detail=words.detail,
        person=author_name(person),
        mine=viewer.user_id == row.user_id,
    )


async def _shown(session: AsyncSession, viewer: Viewer, rows: list[tuple[ChatRequest, User]]) -> list[ChatRequestOut]:
    about = {row.about_id for row, _ in rows}
    projects = await session.scalars(select(Project).where(Project.id.in_(about))) if about else ()
    seen = {project.id for project in projects if can(viewer, project, Action.READ)}
    return [_out(row, person, viewer, hidden=row.about_id not in seen) for row, person in rows]


async def requests_of(session: AsyncSession, run: Run, viewer: Viewer) -> ChatRequests:
    """Return the requests of the chat of `run`, and what its task's chats did."""
    chat = await first_run(session, run)
    query = (
        select(ChatRequest, User)
        .join(User, User.id == ChatRequest.user_id)
        .join(Run, Run.id == ChatRequest.run_id)
        .where(ChatRequest.project_id == run.project_id, func.lower(Run.task_key) == run.task_key.lower())
        .order_by(ChatRequest.created_at, ChatRequest.id)
    )
    found = [(row, person) for row, person in (await session.execute(query)).all()]
    waits = await goes_on(session, run)
    asks = [each for each in found if each[0].state == ChatRequestState.OPEN and each[0].chat_run_id == chat]
    acts = await _shown(session, viewer, [each for each in found if each[0].state != ChatRequestState.OPEN])
    return ChatRequests(
        allow_all=viewer.user_id is not None and await _allows_all(session, chat, viewer.user_id),
        asks=await _shown(session, viewer, asks) if waits else [],
        acts=sorted(acts, key=lambda each: each.at),
    )


async def goes_on(session: AsyncSession, run: Run) -> bool:
    """Whether the chat whose last run is `run` may still go on: open, or a draft."""
    if run.status != RunStatus.FINISHED:
        return True
    return run.outcome != RunOutcome.SUCCEEDED and not await proposal_settled(session, run.id)


def _everything(chat: str, user_id: int) -> tuple[object, ...]:
    """Match a person's Allow all actions of a chat."""
    grant = ChatGrant
    mine = (grant.chat_run_id == chat, grant.user_id == user_id)
    return (*mine, grant.route.is_(None), grant.granted_project_id.is_(None))


async def _allows_all(session: AsyncSession, chat: str, user_id: int) -> bool:
    query = select(ChatGrant.id).where(*_everything(chat, user_id)).limit(1)  # ty: ignore[invalid-argument-type] - columns' conditions
    return await session.scalar(query) is not None


async def allow_all(session: AsyncSession, run: Run, user_id: int, *, on: bool) -> None:
    """Turn the person's Allow all actions of the chat of `run` on or off; the caller commits."""
    chat = await first_run(session, run)
    if not on:
        await session.execute(delete(ChatGrant).where(*_everything(chat, user_id)))  # ty: ignore[invalid-argument-type] - columns' conditions
    elif not await _allows_all(session, chat, user_id):
        session.add(ChatGrant(project_id=run.project_id, chat_run_id=chat, user_id=user_id, granted_at=utcnow()))
    changed(session, ChangeType.RUN, [run.id], run.project_id)


async def found_request(session: AsyncSession, run: Run, request_id: str, user_id: int | None) -> ChatRequest:
    """Return the request, of the chat of `run`; 404 for none there, 403 for one of another person's."""
    row = await session.get(ChatRequest, request_id, with_for_update=True)
    if row is None or row.chat_run_id != await first_run(session, run):
        raise HTTPException(HTTPStatus.NOT_FOUND, "Request not found")
    if row.user_id != user_id:
        person = await session.get_one(User, row.user_id)
        raise HTTPException(HTTPStatus.FORBIDDEN, f"only {author_name(person)} answers this request")
    if row.state != ChatRequestState.OPEN:
        raise HTTPException(HTTPStatus.CONFLICT, "This request was answered already")
    return row


async def answer(session: AsyncSession, row: ChatRequest, *, allow: bool) -> None:
    """Keep its person's answer, and what it holds for in the chat; the caller commits."""
    now, level = utcnow(), ChatRequestLevel(row.level)
    row.state, row.answered_at = ChatRequestState.ALLOWED if allow else ChatRequestState.DENIED, now
    if allow:
        holds = level in {ChatRequestLevel.EASY, ChatRequestLevel.PROJECT}
        row.allowed_by = ChatAllowance.CHAT if holds else ChatAllowance.ONCE
        if holds:
            grant = ChatGrant(project_id=row.project_id, chat_run_id=row.chat_run_id, user_id=row.user_id)
            grant.granted_at = now
            if level is ChatRequestLevel.PROJECT:
                grant.granted_project_id, row.state = row.about_id, ChatRequestState.DONE  # nothing left to do
            else:
                grant.route = row.route
            session.add(grant)
    changed(session, ChangeType.RUN, [row.run_id], row.project_id)
    changed(session, ChangeType.CHAT, [row.run_id], row.project_id, row.run_id)


def _said(row: ChatRequest, now: datetime) -> ChatAnswer:
    if row.state == ChatRequestState.OPEN:
        waits = now < row.created_at + WAIT_ALL
        say = "Call this again." if waits else "End your turn: the request stays, and its answer starts your next turn."
        return ChatAnswer(state="open", waits=waits, say=f"Not answered yet. {say}")
    if row.state == ChatRequestState.DENIED:
        return ChatAnswer(state="denied", waits=False, say="Your person denied this: go on without it.")
    return ChatAnswer(state="allowed", waits=False, say="Make the very same call again: it goes through once.")


async def wait_for(
    sessions: async_sessionmaker[AsyncSession], broker: Broker, asked: tuple[str, str], user_id: int | None, wait: float
) -> ChatAnswer:
    """
    Wait up to `wait` seconds for the answer, never past `WAIT_ALL` of the request; 404 when it is not the caller's.

    `asked`: the run whose agent asked, and the request. No connection is held while it waits.
    """
    run_id, request_id = asked
    until = utcnow() + timedelta(seconds=wait)
    with broker.watch(request_id) as woken:
        while True:
            woken.clear()
            async with sessions() as session, session.begin():
                row = await session.get(ChatRequest, request_id)
                if row is None or row.run_id != run_id or row.user_id != user_id:
                    raise HTTPException(HTTPStatus.NOT_FOUND, "Request not found")
                said, now = _said(row, utcnow()), utcnow()
                if said.state != "open" and row.told_at is None:
                    row.told_at = now
                left = (min(until, row.created_at + WAIT_ALL) - now).total_seconds()
            if said.state != "open" or left <= 0:
                return said
            try:
                await asyncio.wait_for(woken.wait(), min(left, RECHECK_S))
            except TimeoutError:
                continue


def has_request(run: type[Run] = Run) -> ColumnElement[bool]:
    """Match the runs whose task has a request open, in this chat or an earlier one (`open_chats` tells which)."""
    asker = aliased(Run)
    query = exists().where(ChatRequest.state == ChatRequestState.OPEN, asker.id == ChatRequest.run_id)
    return query.where(same_task(asker, run)).correlate(run)


async def open_chats(session: AsyncSession, runs: Iterable[Run]) -> set[str]:
    """Return those of `runs`, each its chat's last, whose chat has a request open."""
    by_task = {(run.project_id, run.task_key.lower()): run for run in runs}
    if not by_task:
        return set()
    query = (
        select(ChatRequest.project_id, func.lower(Run.task_key), ChatRequest.chat_run_id)
        .join(Run, Run.id == ChatRequest.run_id)
        .where(ChatRequest.state == ChatRequestState.OPEN)
        .where(ChatRequest.project_id.in_({project for project, _ in by_task}))
        .distinct()
    )
    asked = {(project, key, chat) for project, key, chat in (await session.execute(query)).all()}
    tasks = {(project, key) for project, key, _ in asked}
    waiting = [run for task, run in by_task.items() if task in tasks and run.outcome != RunOutcome.SUCCEEDED]
    return {run.id for run in waiting if (run.project_id, run.task_key.lower(), await first_run(session, run)) in asked}


async def end_act(session: AsyncSession, viewer: Viewer, acted: ChatActed, status: int, project: Project) -> None:
    """Record how the call ended, and its audit entry when the route wrote none; commits."""
    row = await finish(session, acted, status)
    if row is not None and row.state == ChatRequestState.DONE and not acted.recorded:
        subject = str(row.call.get("path", ""))[: audit.SUBJECT_MAX]
        await audit.record(session, viewer, "chat.act", subject, project=project, detail={"route": row.route})
    await session.commit()
