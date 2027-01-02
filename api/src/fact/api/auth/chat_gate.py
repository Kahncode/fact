"""
Whether a chat's agent may make a call now, or its person is asked first (`docs/spec/chat-access.md`, When it asks).

A route's policy calls it for a chat's token, once the person's role allows the call: the API decides, never the agent.

- `require_project`: a call about a project the chat does not have yet asks for that project, reads included, when the
  person may read it; else it is not found.
- `pass_or_ask`: a write goes through when its person allowed this very call, or by what they allowed before in the
  chat. Otherwise nothing happens: the call is kept with fact's words for it, and answered 428 with the request's id
  (`needs_person`). A call that `NEVER` a chat's, or on what the chat itself is (`ChatAct.own`), is 403.

The chat's run is locked while it decides, so one Allow lets one call through and two calls at once are counted. Each
call let through is a row too, `acting` until `finish` (`fact.api.chat_request_middleware`) says how it ended.
"""

import hashlib
import json
from dataclasses import dataclass, replace
from datetime import datetime
from http import HTTPStatus
from typing import Any

from fact.api.auth.access import Action, ChatActed, ChatScope, Viewer, can, role_of
from fact.api.auth.chat_acts import Asked, ChatAct, Said, Words, act_of, level_of
from fact.api.auth.chat_words import described, use_project
from fact.api.auth.resolvers import not_found
from fact.api.events import ChangeType, changed
from fact.core.chat_request_models import ChatGrant, ChatRequest
from fact.core.enums import AccessRole, ChatAllowance, ChatRequestLevel, ChatRequestState
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run
from fact.core.tasks import gate_of_chat
from fastapi import HTTPException, Request
from fastapi.dependencies.utils import request_body_to_args
from fastapi.exceptions import RequestValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

RUNS_FREE = 10  # the runs a chat starts before each further one asks again, even with Allow all actions on
NEVER = "a chat's agent never does this: the chat's person does it in fact"
DENIED = "your person denied this: go on without it"
CALL_MAX_BYTES = 1_000_000  # of a chat's call: it is kept whole


@dataclass(frozen=True)
class Call:
    """The exact call: any change to it is another one."""

    route: str
    data: dict[str, Any]

    @property
    def hash(self) -> str:
        return hashlib.sha256(json.dumps(self.data, sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class Wanted:
    """A call the chat's agent makes now, as `_decide` weighs it."""

    chat: ChatScope
    user_id: int
    about: Project
    level: ChatRequestLevel
    call: Call
    words: Words
    starts_run: bool = False

    def row(self, state: ChatRequestState, allowed_by: ChatAllowance | None = None) -> ChatRequest:
        return ChatRequest(
            project_id=self.chat.project_id,
            chat_run_id=self.chat.chat_run_id,
            run_id=self.chat.run_id,
            user_id=self.user_id,
            about_id=self.about.id,
            level=self.level,
            state=state,
            allowed_by=allowed_by,
            route=self.call.route,
            call_hash=self.call.hash,
            call=self.call.data,
            words=self.words.model_dump(),
            starts_run=self.starts_run,
            created_at=utcnow(),
        )


def _needs_person(row: ChatRequest) -> HTTPException:
    wait = f"/api/v1/runs/{row.run_id}/chat/requests/{row.id}/answer"
    say = f"Nothing happened: your person is asked first, in the chat. Wait for the answer at GET {wait}"
    return HTTPException(HTTPStatus.PRECONDITION_REQUIRED, {"needs_person": row.id, "wait": wait, "say": say})


async def require_project(request: Request, viewer: Viewer, found: Project) -> None:
    """Ask for `found` when the chat of `viewer`'s token does not have it yet; 404 when its person may not read it."""
    chat = viewer.token.chat if viewer.token is not None else None
    if chat is None or found.id in chat.projects or viewer.user_id is None:
        return
    whole = viewer.whole
    if whole is None or not can(whole, found, Action.READ):
        raise not_found()
    role = AccessRole.ADMIN if whole.factory_admin else role_of(whole, found)
    call = Call("project", {"project": found.id})
    words = use_project(found, role)
    decided = await _decided(request, Wanted(chat, viewer.user_id, found, ChatRequestLevel.PROJECT, call, words))
    raise decided if isinstance(decided, HTTPException) else not_found()


async def pass_or_ask(request: Request, viewer: Viewer, action: Action | None, *, reachable: bool) -> Viewer:
    """Return the viewer with how its write was allowed; raise when its person must answer first, or never lets it."""
    chat = viewer.token.chat if viewer.token is not None else None
    if chat is None or viewer.user_id is None:
        return viewer
    route = request.scope["route"]
    act = act_of(route.dependant)
    level, about = level_of(act, action, reachable=reachable), getattr(request.state, "project", None)
    if level is None or about is None:
        raise HTTPException(HTTPStatus.FORBIDDEN, NEVER)
    async with request.app.state.sessions() as session:
        if act.own and await _is_itself(session, request, chat):
            raise HTTPException(HTTPStatus.FORBIDDEN, NEVER)
        call, body = await _call(request)
        said = await _said(act, Asked(request, session, about, body))
    if said.consequences and level is ChatRequestLevel.EASY:
        level = ChatRequestLevel.CONSEQUENCES
    wanted = Wanted(chat, viewer.user_id, about, level, call, said.words, act.starts_run)
    decided = await _decided(request, wanted)
    if isinstance(decided, HTTPException):
        raise decided
    request.state.chat_acted = decided
    return replace(viewer, acted=decided)


async def _said(act: ChatAct, asked: Asked) -> Said:
    return await (act.wording or described)(asked)


async def _is_itself(session: AsyncSession, request: Request, chat: ChatScope) -> bool:
    """Whether the path names what the chat is: one of its task's session runs, its task, or the gate it is about."""
    path = request.path_params
    if gate_id := path.get("gate_id"):
        return gate_of_chat(chat.task_key) == (path.get("run_id"), gate_id)
    if run_id := path.get("run_id"):
        run = await session.get(Run, str(run_id))
        return run is not None and _same_chat(run, chat)
    return str(path.get("key", "")).lower() == chat.task_key.lower()


def _same_chat(run: Run, chat: ChatScope) -> bool:
    return run.id == chat.run_id or (
        run.project_id == chat.project_id and run.task_key.lower() == chat.task_key.lower() and run.trigger == "plan"
    )


async def _call(request: Request) -> tuple[Call, Any]:
    """Return the call and its body, checked as the route will: one it refuses (422) is never asked about."""
    raw, body, route = await request.body(), None, request.scope["route"]
    if len(raw) > CALL_MAX_BYTES:
        raise HTTPException(HTTPStatus.CONTENT_TOO_LARGE, f"a chat's call is at most {CALL_MAX_BYTES} bytes")
    if raw:
        if "json" not in request.headers.get("content-type", ""):
            raise HTTPException(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "send the body as application/json")
        try:
            body = json.loads(raw)
        except ValueError as exc:
            raise HTTPException(HTTPStatus.UNPROCESSABLE_CONTENT, f"the body is not JSON: {exc}") from exc
    if fields := route.dependant.body_params:
        embed = route._embed_body_fields  # noqa: SLF001 - as FastAPI reads the body for this route
        _, errors = await request_body_to_args(body_fields=fields, received_body=body, embed_body_fields=embed)
        if errors:
            raise RequestValidationError(errors, body=body)
    data = {"method": request.method, "path": request.url.path, "query": request.url.query, "body": body}
    return Call(f"{request.method} {route.path}", data), body


async def lock_chat(session: AsyncSession, chat_run_id: str) -> None:
    """Hold the chat until the transaction ends: its calls and what its person allows are decided one at a time."""
    await session.execute(select(Run.id).where(Run.id == chat_run_id).with_for_update(key_share=True))


async def _decided(request: Request, wanted: Wanted) -> ChatActed | HTTPException:
    """Decide in a transaction of its own, which ends before the route starts one: what the agent is told is kept."""
    async with request.app.state.sessions() as session, session.begin():
        await lock_chat(session, wanted.chat.chat_run_id)
        found = await _decide(session, wanted)
        if isinstance(found, ChatRequest):
            session.add(found)
            await session.flush()
            state = ChatRequestState(found.state)
            changed(session, ChangeType.RUN, [found.run_id], found.project_id)
            if state is ChatRequestState.OPEN:
                changed(session, ChangeType.CHAT, [found.run_id], found.project_id, found.run_id)
                log.info("chat_request_opened", run_id=found.run_id, request_id=found.id, route=found.route)
                return _needs_person(found)
            return ChatActed(found.id, found.run_id, ChatAllowance(found.allowed_by or ChatAllowance.ONCE))
        return found


async def _decide(session: AsyncSession, wanted: Wanted) -> ChatRequest | HTTPException:
    """Return the call's row: `acting` when it goes through, `open` when its person is asked; or that they denied it."""
    last = await session.scalar(
        select(ChatRequest)
        .where(
            ChatRequest.chat_run_id == wanted.chat.chat_run_id,
            ChatRequest.user_id == wanted.user_id,
            ChatRequest.call_hash == wanted.call.hash,
        )
        .order_by(ChatRequest.created_at.desc(), ChatRequest.id.desc())
        .limit(1)
    )
    if last is not None and last.state == ChatRequestState.OPEN:
        return last
    if last is not None and last.state == ChatRequestState.DENIED and last.told_at is None:
        last.told_at = utcnow()
        return HTTPException(HTTPStatus.FORBIDDEN, DENIED)
    if last is not None and last.state == ChatRequestState.ALLOWED:
        last.state, last.told_at = ChatRequestState.ACTING, last.told_at or utcnow()
        return last
    if (allowed_by := await _allowed(session, wanted)) is not None:
        return wanted.row(ChatRequestState.ACTING, allowed_by)
    return wanted.row(ChatRequestState.OPEN)


async def _allowed(session: AsyncSession, wanted: Wanted) -> ChatAllowance | None:
    """Say how what the person allowed before in the chat lets the call through; None when it does not."""
    if wanted.level in {ChatRequestLevel.ADMIN, ChatRequestLevel.PROJECT}:
        return None
    if wanted.starts_run and await runs_left(session, wanted.chat.chat_run_id) <= 0:
        return None
    mine = (ChatGrant.chat_run_id == wanted.chat.chat_run_id, ChatGrant.user_id == wanted.user_id)
    grants = (await session.execute(select(ChatGrant.route, ChatGrant.granted_project_id).where(*mine))).all()
    if wanted.level is ChatRequestLevel.EASY and wanted.call.route in {grant.route for grant in grants}:
        return ChatAllowance.CHAT
    if any(grant.route is None and grant.granted_project_id is None for grant in grants):
        return ChatAllowance.ALLOW_ALL
    return None


async def runs_left(session: AsyncSession, chat_run_id: str) -> int:
    """Count the runs the chat's agent may still start before each asks: whoever for, those allowed or starting used."""
    counted = (ChatRequestState.ALLOWED, ChatRequestState.ACTING, ChatRequestState.DONE)
    query = select(func.count(ChatRequest.id)).where(
        ChatRequest.chat_run_id == chat_run_id, ChatRequest.starts_run, ChatRequest.state.in_(counted)
    )
    return RUNS_FREE - (await session.scalar(query) or 0)


async def finish(session: AsyncSession, act: ChatActed, status: int, at: datetime | None = None) -> ChatRequest | None:
    """Record how the call let through as `act` ended, by the route's answer; the caller commits."""
    row = await session.get(ChatRequest, act.request_id)
    if row is None or row.state != ChatRequestState.ACTING:  # its project went with it
        return None
    row.state = ChatRequestState.DONE if status < HTTPStatus.BAD_REQUEST else ChatRequestState.FAILED
    row.ended_at = at or utcnow()
    changed(session, ChangeType.RUN, [row.run_id], row.project_id)
    return row
