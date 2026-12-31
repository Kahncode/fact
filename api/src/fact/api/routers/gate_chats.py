"""
Read a gate's chat (`docs/spec/asking-a-person.md`, Talking it through; `fact.api.gate_chats`).

`GET` serves the chat before it has a run too (its task's key, its project, its last run if any, and its gate), for its
page opened by link. It starts, goes on and is discarded as any chat, by its task's key (`fact.api.routers.planning`,
`fact.api.routers.planning_drafts`), and its session is prepared so (`fact.api.routers.chat_prepare`).

The gate is answered as any gate is (`POST /runs/{run_id}/gates/{gate_id}`), which ends the chat and discards the plan
it holds, if any (`holds_plan`: its card asks the person to confirm first). A chat that ends in a plan commits it as any
chat does, about the gated run's task (`fact.api.routers.plan_endings`).
"""

from typing import Annotated

from fact.api.auth import USER
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_gate
from fact.api.counted_runs import last_open_or_started
from fact.api.deps import get_session
from fact.api.gate_chats import Gate, chat_key, find_gate, project_of
from fact.api.mirror.store import find
from fact.core.enums import OPEN_RUN_STATUSES, RunOutcome
from fact.core.models import Project, Run, RunOutputRow
from fact.core.run_output_keys import PROPOSAL_KEY, SETTLED_PROPOSALS
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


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
