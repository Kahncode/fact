"""
Preparing a chat's session while the person types (`docs/spec/planning-sessions.md`, Starting).

`POST /projects/{project}/chat/prepare` (`write`) prepares the person's planning chat: a new one, or a task's
(`task_key`: a draft's, or a task with no planning run yet, as Plan or Chat opens its page);
`POST /projects/{project}/edit/prepare` (`admin`, as AI edit itself) the project's AI edit;
`POST /runs/{run_id}/gates/{gate_id}/chat/prepare` (those who may answer the gate) a gate's chat, as Chat opens its
page, which creates the gate's chat task (internal, listed nowhere until a run of it) when it has none. Each answers at
once whether a session is prepared (`fact.api.prepared_sessions`): it creates no run, takes no slot and calls no model.
`prepared` False means nothing is shown and the first message prepares its session itself. Asking for another chat
replaces the person's prepared session in that project.
"""

from typing import Annotated

from fact.api import prepared_sessions
from fact.api.auth import USER
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_gate, by_project
from fact.api.deps import get_session
from fact.api.gate_chats import chat_task, find_gate
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


class ChatPrepareIn(BaseModel):
    task_key: str | None = Field(default=None, max_length=300)  # a draft's task; None: a new chat


class Prepared(BaseModel):
    prepared: bool  # a session waits for the first message; False: it prepares its own


async def _prepare(request: Request, session: AsyncSession, name: str, *, edit: bool, key: str | None) -> Prepared:
    user = prepared_sessions.person(request.state.viewer.user_id)
    workflow: prepared_sessions.ChatWorkflow = "edit" if edit else "plan"
    chat = prepared_sessions.Chat(project=name, user=user, workflow=workflow, key=key)
    return Prepared(prepared=await prepared_sessions.prepare(request.app.state, session, chat))


@router.post("/projects/{project}/chat/prepare", dependencies=[project("write", by_project())])
async def prepare_chat(project: str, request: Request, session: Session, body: ChatPrepareIn | None = None) -> Prepared:
    """Prepare the person's session of a new planning chat, or of a draft's (`task_key`)."""
    key = body.task_key if body is not None else None
    return await _prepare(request, session, project, edit=False, key=key)


@router.post("/projects/{project}/edit/prepare", dependencies=[project("admin", by_project())])
async def prepare_edit(project: str, request: Request, session: Session) -> Prepared:
    """Prepare the person's session of the project's AI edit, when its task exists (a draft, an open PR)."""
    return await _prepare(request, session, project, edit=True, key=None)


@router.post("/runs/{run_id}/gates/{gate_id}/chat/prepare", dependencies=[project("write", by_gate())])
async def prepare_gate_chat(run_id: str, gate_id: str, request: Request, session: Session) -> Prepared:
    """Prepare the person's session of the gate's chat, kept under the project it works for; none once it closed."""
    gate = await find_gate(session, run_id, gate_id)
    if not gate.is_open:
        return Prepared(prepared=False)
    task = await chat_task(session, gate)
    user = prepared_sessions.person(request.state.viewer.user_id)
    chat = prepared_sessions.Chat(project=task.subject or "", user=user, workflow="chat", key=task.key)
    return Prepared(prepared=await prepared_sessions.prepare(request.app.state, session, chat))
