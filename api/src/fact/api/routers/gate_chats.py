"""
A gate's chat (`docs/spec/asking-a-person.md`, Talking it through; `fact.api.gate_chats`): start it, read it.

The person speaks first (`docs/spec/planning-sessions.md`, Starting): Chat opens the chat's page, which `GET` serves
before it has a run (its task, its project, its last run if any, and its gate), and the first message starts the run.
`POST /runs/{run_id}/gates/{gate_id}/chat` (those who may answer the gate) is that message, `{message, choice}`: its
task is created the first time, and a new run of the factory's `chat` workflow starts on the gate's context
(`fact.api.gate_chat_context`), the message its first turn's prompt (`RunInput.resume_message`), a person's start
(`start_task` with `plan`, trigger `plan`) on the pool of the project it works for, its cost that project's. It takes
the session prepared as the page opened (`fact.api.prepared_sessions`, `chat`), when there is one. 409 once the gate is
closed (answered, or its run ended), and while the chat's run is open: a message to it goes to its session.

The gate is answered as any gate is (`POST /runs/{run_id}/gates/{gate_id}`), which ends the chat.
"""

from typing import Annotated

from fact.api import audit, prepared_sessions
from fact.api.auth import USER
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_gate
from fact.api.authors import author_of
from fact.api.deps import get_session
from fact.api.gate_chat_context import gate_context
from fact.api.gate_chats import Gate, chat_key, chat_task, find_gate, last_run, subject_of
from fact.api.mirror.store import find
from fact.api.planning_sessions import reopen_session_task, session_not_started
from fact.api.routers.run_start import RunStart, start_task
from fact.api.run_start import ACTIVE_STATUSES
from fact.core.conversation import MESSAGE_MAX_CHARS
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.logging import get_logger
from fact.core.models import Project
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


class GateChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=MESSAGE_MAX_CHARS)  # the person's first message: the first prompt
    choice: str | None = Field(default=None, max_length=100)  # the pick of the composer's model picker; None: default


class GateChat(BaseModel):
    """A gate's chat: its task, the project it is about, its last run, and its gate."""

    key: str  # its task, `fact:_factory/gate-<run id>.<gate id>`
    project: str  # the project it works for: its page is that project's chat `key`
    run_id: str | None = None  # its last run, once Chat opened it: the open one, else the one that ended
    running: bool = False  # that run is open: a message continues it
    gate_run_id: str
    gate_project: str  # the gated run's own project: its page is that project's run `gate_run_id`
    gate_id: str
    gate_open: bool  # the gate waits for its answer; once answered (or its run ended) the chat is over
    question: str  # what the gate asks, as its run wrote it
    human_need: str | None = None  # `action`, `instruction` or `retry`; None for a choice


async def _read(session: AsyncSession, gate: Gate) -> GateChat:
    key = chat_key(gate.run.id, gate.gate_id)
    task = await find(session, key)
    run = await last_run(session, key) if task is not None else None
    return GateChat(
        key=task.key if task is not None else key,
        project=task.subject if task is not None and task.subject else await subject_of(session, gate.run),
        run_id=run.id if run is not None else None,
        running=run is not None and run.status in ACTIVE_STATUSES,
        gate_run_id=gate.run.id,
        gate_project=await session.scalar(select(Project.name).where(Project.id == gate.run.project_id)) or "",
        gate_id=gate.gate_id,
        gate_open=gate.is_open,
        question=gate.question,
        human_need=gate.human_need,
    )


@router.get("/runs/{run_id}/gates/{gate_id}/chat", dependencies=[project("read", by_gate(), anonymous=True)])
async def read_gate_chat(run_id: str, gate_id: str, session: Session) -> GateChat:
    """Read the gate's chat: its task, project and last run (none before Chat opened it), and its gate."""
    return await _read(session, await find_gate(session, run_id, gate_id))


@router.post(
    "/runs/{run_id}/gates/{gate_id}/chat",
    dependencies=[project("write", by_gate())],
    status_code=status.HTTP_201_CREATED,
)
async def open_gate_chat(run_id: str, gate_id: str, body: GateChatIn, request: Request, session: Session) -> GateChat:
    """Start the gate's chat on the person's first message (module docstring); 409 once closed or while its run is open."""
    message = body.message.strip()
    if not message:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The message is blank")
    gate = await find_gate(session, run_id, gate_id)
    if not gate.is_open:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Gate {gate_id} of run {run_id} is closed: it has no chat now")
    task = await chat_task(session, gate)
    run = await last_run(session, task.key)
    if run is not None and run.status in ACTIVE_STATUSES:
        raise HTTPException(status.HTTP_409_CONFLICT, f"The chat of gate {gate_id} is open: send it the message")
    if task.state != "open":  # a start that failed closed it: the gate is still open
        reopen_session_task(task)
        await session.commit()
    viewer = request.state.viewer.user_id
    prepared = await prepared_sessions.take(session, task.subject or "", viewer, "chat", task.key)
    context = await gate_context(session, gate, task.key)
    start = RunStart(task_key=task.key, project=FACTORY_PROJECT, override_deps=True, handoff=False)
    try:
        started = await start_task(
            request.app.state,
            start,
            session,
            plan=True,
            user=viewer,
            author=await author_of(request, session),
            opening_context=context,
            message=message,
            choice=body.choice,
            run_id=prepared,
        )
    except Exception:  # a refusal, Temporal down or anything else: a chat task no run took goes
        await session.rollback()
        await session_not_started(session, task.key)
        raise
    log.info("gate_chat_started", run_id=run_id, gate_id=gate_id, chat_run_id=started.run_id)
    await audit.record(session, request, "gate.chat", task.key, detail={"run_id": run_id, "gate_id": gate_id})
    await session.commit()
    return await _read(session, gate)
