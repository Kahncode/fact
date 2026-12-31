"""
What a person allows in a chat: one request, or what holds for the chat (`docs/spec/chat-access.md`, When it asks).

An answer that holds in the chat, and Allow all actions, also allow that person's requests already open there which they
cover, as the agent would not be asked for them now (`covered`). An admin action, another project and a run past the
free ones stay open. The chat is locked first (`fact.api.auth.chat_gate.lock_chat`), so no call is decided meanwhile.
"""

from fact.api.auth.chat_gate import lock_chat, runs_left
from fact.api.auth.chat_scope import first_run
from fact.api.events import ChangeType, changed
from fact.core.chat_request_models import ChatGrant, ChatRequest
from fact.core.enums import ChatAllowance, ChatRequestLevel, ChatRequestState
from fact.core.model_columns import utcnow
from fact.core.models import Run
from sqlalchemy import ColumnElement, delete, select
from sqlalchemy.ext.asyncio import AsyncSession


def _everything(chat: str, user_id: int) -> tuple[ColumnElement[bool], ...]:
    """Match a person's Allow all actions of a chat."""
    mine = (ChatGrant.chat_run_id == chat, ChatGrant.user_id == user_id)
    return (*mine, ChatGrant.route.is_(None), ChatGrant.granted_project_id.is_(None))


async def allows_all(session: AsyncSession, chat: str, user_id: int) -> bool:
    return await session.scalar(select(ChatGrant.id).where(*_everything(chat, user_id)).limit(1)) is not None


async def _covered(session: AsyncSession, chat: str, user_id: int, *which: ColumnElement[bool]) -> list[ChatRequest]:
    """Return the person's open requests of the chat among `which`, oldest first, less the runs past the free ones."""
    query = (
        select(ChatRequest)
        .where(ChatRequest.chat_run_id == chat, ChatRequest.user_id == user_id)
        .where(ChatRequest.state == ChatRequestState.OPEN, *which)
        .order_by(ChatRequest.created_at, ChatRequest.id)
    )
    found = list(await session.scalars(query))
    starts = [row.id for row in found if row.starts_run]
    asks = set(starts[max(await runs_left(session, chat), 0) :]) if starts else set()
    return [row for row in found if row.id not in asks]


async def covered_by_all(session: AsyncSession, run: Run, user_id: int) -> list[ChatRequest]:
    """Return the open requests of the chat of `run` that the person's Allow all actions covers, the chat locked."""
    chat = await first_run(session, run)
    await lock_chat(session, chat)
    levels = (ChatRequestLevel.EASY, ChatRequestLevel.CONSEQUENCES)
    return await _covered(session, chat, user_id, ChatRequest.level.in_(levels))


async def covered_by_answer(session: AsyncSession, row: ChatRequest) -> list[ChatRequest]:
    """Return the other open requests that allowing `row` covers: the same action, when it is easy to undo."""
    if row.level != ChatRequestLevel.EASY:
        return []
    same = (ChatRequest.level == ChatRequestLevel.EASY, ChatRequest.route == row.route, ChatRequest.id != row.id)
    return await _covered(session, row.chat_run_id, row.user_id, *same)


def _answered(session: AsyncSession, row: ChatRequest, state: ChatRequestState, by: ChatAllowance | None) -> None:
    row.state, row.allowed_by, row.answered_at = state, by, utcnow()
    changed(session, ChangeType.RUN, [row.run_id], row.project_id)
    changed(session, ChangeType.CHAT, [row.run_id], row.project_id, row.run_id)


async def allow_all(session: AsyncSession, run: Run, user_id: int, *, on: bool) -> None:
    """Turn the person's Allow all actions of the chat of `run` on or off; the caller commits."""
    chat = await first_run(session, run)
    if not on:
        await session.execute(delete(ChatGrant).where(*_everything(chat, user_id)))
    elif not await allows_all(session, chat, user_id):
        session.add(ChatGrant(project_id=run.project_id, chat_run_id=chat, user_id=user_id, granted_at=utcnow()))
    changed(session, ChangeType.RUN, [run.id], run.project_id)


async def allow_covered(session: AsyncSession, run: Run, user_id: int) -> list[ChatRequest]:
    """Allow what Allow all actions covers of the chat's open requests, and return it; the caller commits."""
    rows = await covered_by_all(session, run, user_id)
    for row in rows:
        _answered(session, row, ChatRequestState.ALLOWED, ChatAllowance.ALLOW_ALL)
    return rows


async def answer(session: AsyncSession, row: ChatRequest, *, allow: bool) -> list[ChatRequest]:
    """Keep its person's answer, and what it holds for in the chat; return what it answered. The caller commits."""
    if not allow:
        _answered(session, row, ChatRequestState.DENIED, None)
        return [row]
    level = ChatRequestLevel(row.level)
    if level not in {ChatRequestLevel.EASY, ChatRequestLevel.PROJECT}:
        _answered(session, row, ChatRequestState.ALLOWED, ChatAllowance.ONCE)
        return [row]
    grant = ChatGrant(project_id=row.project_id, chat_run_id=row.chat_run_id, user_id=row.user_id, granted_at=utcnow())
    session.add(grant)
    if level is ChatRequestLevel.PROJECT:
        grant.granted_project_id = row.about_id
        _answered(session, row, ChatRequestState.DONE, ChatAllowance.CHAT)  # nothing left to do
        return [row]
    grant.route = row.route
    rows = [row, *await covered_by_answer(session, row)]
    for each in rows:
        _answered(session, each, ChatRequestState.ALLOWED, ChatAllowance.CHAT)
    return rows
