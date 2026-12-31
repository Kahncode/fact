"""
Preparing a chat's session while the person types (`docs/spec/planning-sessions.md`, Starting).

`POST /projects/{project}/chat/prepare` (`write`) prepares the person's chat: a new one, or a task's (`task_key`: a
draft's, or a task with no chat yet). A gate's chat task (internal, listed nowhere until a run of it) is created when it
has none, and nothing is prepared once its gate closed. It answers at once whether a session is prepared (`fact.api.prepared_sessions`): it creates no run, takes no slot and calls no model.
`prepared` False means nothing is shown and the first message prepares its session itself. Asking for another chat
replaces the person's prepared session in that project.
"""

from typing import Annotated

from fact.api import prepared_sessions
from fact.api.auth import USER
from fact.api.auth.chat_acts import ChatLevel, chat_act
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_project
from fact.api.deps import get_session
from fact.api.gate_chats import chat_task, gate_of_key
from fact.core.tasks import gate_of_chat
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


class ChatPrepareIn(BaseModel):
    task_key: str | None = Field(default=None, max_length=300)  # a draft's task; None: a new chat


class Prepared(BaseModel):
    prepared: bool  # a session waits for the first message; False: it prepares its own


@router.post(
    "/projects/{project}/chat/prepare", dependencies=[project("write", by_project()), chat_act(ChatLevel.NEVER)]
)
async def prepare_chat(project: str, request: Request, session: Session, body: ChatPrepareIn | None = None) -> Prepared:
    """Prepare the person's session of a new chat, or of the one on `task_key`."""
    key = body.task_key if body is not None else None
    if key is not None and gate_of_chat(key) is not None:
        gate = await gate_of_key(session, project, key)
        if not gate.is_open:
            return Prepared(prepared=False)
        await chat_task(session, gate)
    user = prepared_sessions.person(request.state.viewer.user_id)
    chat = prepared_sessions.Chat(project=project, user=user, key=key)
    return Prepared(prepared=await prepared_sessions.prepare(request.app.state, session, chat))
