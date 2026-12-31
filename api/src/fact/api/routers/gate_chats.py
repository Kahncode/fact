"""
A gate's chat (`docs/spec/asking-a-person.md`, Talking it through; `fact.api.gate_chats`): start it, read it.

The person speaks first (`docs/spec/planning-sessions.md`, Starting): Chat sends its default message with the click,
which starts the run. `GET` serves the chat before it has a run too (its task, its project, its last run if any, and its
gate), for its page opened by link.
`POST /runs/{run_id}/gates/{gate_id}/chat` (those who may answer the gate) is that message, `{message, choice}`: its
task is created the first time, in the gated run's project, and a new run of fact's built-in `gate_chat` workflow starts on
the gate's context (`fact.api.gate_chat_context`), the message its first turn's prompt (`RunInput.resume_message`), a
person's start (`start_task` with `plan`, trigger `plan`): a run of that project, on its pool, at its cost. It takes
the session prepared while the person typed (`fact.api.prepared_sessions`, `gate_chat`), when there is one. 409 once the gate is
closed (answered, or its run ended), and while the chat's run is open: a message to it goes to its session.

The gate is answered as any gate is (`POST /runs/{run_id}/gates/{gate_id}`), which ends the chat and discards the plan
it holds, if any (`holds_plan`: its card asks the person to confirm first). A chat that ends in a plan commits it as a
planning session does, about the gated run's task (`fact.api.routers.plan_endings`).
"""

from typing import Annotated

from fact.api import audit, prepared_sessions
from fact.api.auth import USER
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_gate
from fact.api.authors import author_of
from fact.api.chat_uploads import FileIds, sending
from fact.api.counted_runs import last_open_or_started
from fact.api.deps import get_session
from fact.api.gate_chat_context import gate_context
from fact.api.gate_chats import Gate, chat_key, chat_task, find_gate, project_of
from fact.api.mirror.store import find
from fact.api.planning_sessions import reopen_session_task, session_not_started
from fact.api.question_answers import Answers, message_text, refuse_blank
from fact.api.start_task import RunStart, start_task
from fact.core.conversation import MESSAGE_MAX_CHARS
from fact.core.enums import OPEN_RUN_STATUSES, RunOutcome
from fact.core.logging import get_logger
from fact.core.models import Project, Run, RunOutputRow
from fact.core.run_output_keys import PROPOSAL_KEY, SETTLED_PROPOSALS
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


class GateChatIn(BaseModel):
    message: str = Field(default="", max_length=MESSAGE_MAX_CHARS)  # the person's message: the run's first prompt
    answers: Answers  # instead of a message, to what the agent asked in the chat's last run
    files: FileIds
    choice: str | None = Field(default=None, max_length=100)  # the pick of the composer's model picker; None: default


class GateChat(BaseModel):
    """A gate's chat: its task, the project it is about, its last run, and its gate."""

    key: str  # its task, `fact:<project>/gate-<run id>.<gate id>`
    project: str  # its task's project, the gated run's: its page is that project's chat `key`
    run_id: str | None = None  # its last run, once Chat opened it: the open one, else the one that ended
    running: bool = False  # that run is open: a message continues it
    gate_run_id: str
    gate_project: str  # the gated run's own project: its page is that project's run `gate_run_id`
    task_key: str  # the gated run's task, which a plan is about
    gate_id: str
    gate_open: bool  # the gate waits for its answer; once answered (or its run ended) the chat is over
    question: str  # what the gate asks, as its run wrote it
    human_need: str | None = None  # `action`, `instruction` or `retry`; None for a choice
    approve_label: str | None = None  # a choice's own names for its two buttons, where its workflow gave them
    decline_label: str | None = None
    holds_plan: bool = False  # an uncommitted plan, not only an answer: answering the gate discards it


async def _read(session: AsyncSession, gate: Gate) -> GateChat:
    name = await project_of(session, gate.run)
    key = chat_key(name, gate.run.id, gate.gate_id)
    task = await find(session, key)
    run = await last_open_or_started(session, key) if task is not None else None
    return GateChat(
        key=task.key if task is not None else key,
        project=name,
        run_id=run.id if run is not None else None,
        running=run is not None and run.status in OPEN_RUN_STATUSES,
        gate_run_id=gate.run.id,
        gate_project=await session.scalar(select(Project.name).where(Project.id == gate.run.project_id)) or "",
        task_key=gate.run.task_key,
        gate_id=gate.gate_id,
        gate_open=gate.is_open,
        question=gate.question,
        human_need=gate.details.human_need,
        approve_label=gate.details.approve_label,
        decline_label=gate.details.decline_label,
        holds_plan=run is not None and await _holds_plan(session, run),
    )


async def _holds_plan(session: AsyncSession, run: Run) -> bool:
    """Whether the chat's last run holds a plan nobody committed: tasks to write, or the commit subject of a spec change."""
    if run.outcome == RunOutcome.SUCCEEDED:
        return False
    query = select(RunOutputRow.data).where(
        RunOutputRow.run_id == run.id,
        RunOutputRow.key == PROPOSAL_KEY,
        RunOutputRow.state.is_(None) | RunOutputRow.state.not_in(SETTLED_PROPOSALS),
    )
    data = await session.scalar(query) or {}
    return any(data.get(field) for field in ("create", "edit", "close", "commit_title"))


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
    message = message_text(body.message, body.answers).strip()
    refuse_blank(message, body.files)
    gate = await find_gate(session, run_id, gate_id)
    if not gate.is_open:
        raise HTTPException(status.HTTP_409_CONFLICT, "The gate is closed: it has no chat now")
    task = await chat_task(session, gate)
    run = await last_open_or_started(session, task.key)
    if run is not None and run.status in OPEN_RUN_STATUSES:
        raise HTTPException(status.HTTP_409_CONFLICT, "The gate's chat is open: send it the message")
    if task.state != "open":  # a start that failed closed it: the gate is still open
        await reopen_session_task(session, task)
        await session.commit()
    viewer = request.state.viewer.user_id
    prepared = await prepared_sessions.take(session, task.project or "", viewer, "gate_chat", task.key)
    context = await gate_context(session, gate, task.key)
    key = task.key  # read now: a refusal's rollback expires the row
    start = RunStart(task_key=key, project=task.project, override_deps=True, handoff=False)
    try:
        async with sending(request, session, task.project or "", body.files) as files:
            started = await start_task(
                request.app.state,
                start,
                session,
                plan=True,
                user=viewer,
                author=await author_of(request, session),
                opening_context=context,
                message=message,
                answers=body.answers,
                files=files,
                choice=body.choice,
                prepared=prepared,
            )
    except Exception:  # a refusal, Temporal down or anything else: a chat task no run took goes
        await session.rollback()
        await session_not_started(session, key)
        raise
    log.info("gate_chat_started", run_id=run_id, gate_id=gate_id, chat_run_id=started.run_id)
    await audit.record(session, request, "gate.chat", key, detail={"run_id": run_id, "gate_id": gate_id})
    await session.commit()
    return await _read(session, gate)
