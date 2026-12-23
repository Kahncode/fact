"""
A gate's chat (`docs/spec/asking-a-person.md`, Talking it through): a person talks a gate through with an agent.

A gate has one chat, its *chat task*: an internal task of the factory project, `fact:_factory/gate-<run id>.<gate id>`
(`fact.core.tasks.gate_chat_name`), whose workflow is the factory's `chat` and whose subject is the project of the
gated run (an onboarding run's, the project it onboards). Its runs work for that project (`Run.for_project_id`: its
pool, its cost, its people), in a light workspace of its repositories on the gated run's branch
(`fact.api.run_start_internal`), read-only. Chat opens its page and starts nothing: the person's first message starts a
new run on the gate's context (`fact.api.gate_chat_context`), and a chat run still open takes their next messages.

It ends with its gate. Once the gate's step finishes (answered from the chat, the card or anywhere else) or its run
ends, `close_chats` closes the chat task `completed`, which takes it out of the Chats list, and `end_chats` stops its
open run, whose end notifies no one (the workflow's `notify_end`).
"""

from dataclasses import dataclass
from typing import Any

from fact.api.internal_tasks import InternalTaskExistsError, create_internal_task
from fact.api.mirror.store import find
from fact.api.planning_sessions import COMPLETED, close_session_task
from fact.api.run_start import ACTIVE_STATUSES
from fact.api.temporal import run_client
from fact.core.enums import RunStatus, StepExecutor, StepStatus
from fact.core.factory_project import FACTORY_PROJECT, GATE_CHAT_WORKFLOW, is_factory
from fact.core.logging import get_logger
from fact.core.models import Project, Run, Step
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import gate_chat_name, gate_of_chat, internal_key
from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

log = get_logger(__name__)

GATE_CLOSED = "gate closed"  # the stop reason of a chat whose gate was answered, or whose run ended
CHAT_TITLE = "Talk through gate {gate_id} of {task}"


@dataclass(frozen=True)
class Gate:
    """A gate of a run, from its gate step: its id, whether it is still open, and what it asks."""

    run: Run
    step: Step
    gate_id: str

    @property
    def details(self) -> dict[str, Any]:
        details = (self.step.outputs or {}).get("details")
        return details if isinstance(details, dict) else {}

    @property
    def is_open(self) -> bool:
        return self.step.status != StepStatus.FINISHED and self.run.status != RunStatus.FINISHED

    @property
    def question(self) -> str:
        return str(self.details.get("summary") or "")

    @property
    def human_need(self) -> str | None:
        need = self.details.get("human_need")
        return need if isinstance(need, str) else None


async def find_gate(session: AsyncSession, run_id: str, gate_id: str) -> Gate:
    """Return gate `gate_id` of run `run_id`, from its gate step; 404 when the run has no such gate."""
    run = await session.get(Run, run_id)
    query = select(Step).where(Step.run_id == run_id, Step.executor == StepExecutor.GATE)
    step = next(
        (row for row in await session.scalars(query) if (row.outputs or {}).get("gate_id") == gate_id),
        None,
    )
    if run is None or step is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Run {run_id} has no gate {gate_id}")
    return Gate(run, step, gate_id)


def chat_key(run_id: str, gate_id: str) -> str:
    return internal_key(FACTORY_PROJECT, gate_chat_name(run_id, gate_id))


async def last_run(session: AsyncSession, key: str) -> Run | None:
    """Return the chat task's newest run that is open or started (a start that never reached Temporal is skipped)."""
    query = (
        select(Run)
        .where(func.lower(Run.task_key) == key.lower())
        .where(Run.status.in_(ACTIVE_STATUSES) | Run.started_at.is_not(None))
        .order_by(Run.created_at.desc(), Run.id.desc())
        .limit(1)
    )
    return await session.scalar(query)


async def subject_of(session: AsyncSession, run: Run) -> str:
    """
    Return the project whose repositories the gate's chat reads: the one the gated run works for, else its own.

    A factory run (onboarding) works on its task's subject: that project. 409 when the run is about no project.
    """
    project = await session.get(Project, run.for_project_id or run.project_id)
    name = project.name if project is not None else None
    if name is not None and is_factory(name):
        row = await find(session, run.task_key)
        name = row.subject if row is not None else None
    if not name:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Run {run.id} works on no project's repositories to read")
    return name


async def chat_task(session: AsyncSession, gate: Gate) -> MirroredTask:
    """Return the gate's chat task, created (and committed) when it has none yet."""
    key = chat_key(gate.run.id, gate.gate_id)
    if (row := await find(session, key)) is not None:
        return row
    subject = await subject_of(session, gate.run)
    try:
        return await create_internal_task(
            session,
            FACTORY_PROJECT,
            gate_chat_name(gate.run.id, gate.gate_id),
            title=CHAT_TITLE.format(gate_id=gate.gate_id, task=gate.run.task_key),
            body="",
            work_type="chore",
            subject=subject,
            workflow=GATE_CHAT_WORKFLOW,
        )
    except InternalTaskExistsError, IntegrityError:
        await session.rollback()  # another Chat created it meanwhile: take that one
    if (row := await find(session, key)) is None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Could not create the chat of gate {gate.gate_id}")
    return row


async def close_chats(session: AsyncSession, run_id: str, gate_id: str | None = None) -> list[Run]:
    """
    Close the open chat tasks of the run's gate `gate_id` (None: of every gate of the run); return their open runs.

    The caller commits, then ends those runs (`end_chats`).
    """
    start = internal_key(FACTORY_PROJECT, gate_chat_name(run_id, gate_id or ""))
    query = select(MirroredTask).where(
        MirroredTask.key.startswith(start, autoescape=True), MirroredTask.state == "open"
    )
    rows = [row for row in await session.scalars(query) if _of_gate(row.key, run_id, gate_id)]
    runs: list[Run] = []
    for row in rows:
        await close_session_task(session, row, COMPLETED)
        open_runs = select(Run).where(func.lower(Run.task_key) == row.key.lower(), Run.status.in_(ACTIVE_STATUSES))
        runs += list(await session.scalars(open_runs))
    return runs


async def answered_gate_chats(session: AsyncSession, step: Step, was: str) -> list[str]:
    """Close the chat of a gate whose step just finished (`close_chats`); return its open runs to stop."""
    gate_id = (step.outputs or {}).get("gate_id")
    if step.executor != StepExecutor.GATE or step.status != StepStatus.FINISHED or was == StepStatus.FINISHED:
        return []
    return [chat.id for chat in await close_chats(session, step.run_id, gate_id)] if isinstance(gate_id, str) else []


def _of_gate(key: str, run_id: str, gate_id: str | None) -> bool:
    gate = gate_of_chat(key)
    return gate is not None and gate[0] == run_id and (gate_id is None or gate[1] == gate_id)


async def end_chats(state: State, run_ids: list[str]) -> None:
    """
    Stop each of the chats' open runs `run_ids` (`GATE_CLOSED`), in a session of its own (a background task's).

    Best effort: a run Temporal does not stop is closed already as a chat, and only waits for a message no one sends.
    """
    async with state.sessions() as session:
        for run_id in run_ids:
            run = await session.get(Run, run_id)
            if run is None:
                continue
            try:
                client = await run_client(state.temporal, session, state.settings, run)
                await client.get_workflow_handle(run.workflow_id).cancel(reason=GATE_CLOSED)
            except Exception as exc:  # noqa: BLE001 - logged; the gate's answer stands whatever happens here
                log.warning("gate_chat_not_stopped", run_id=run_id, error=str(exc))
                continue
            log.info("gate_chat_stopped", run_id=run_id, task_key=run.task_key)
