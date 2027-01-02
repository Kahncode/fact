"""
A gate's chat (`docs/spec/asking-a-person.md`, Talking it through): a person talks a gate through with an agent.

A gate has one chat, its *chat task*: an internal task of the gated run's project,
`fact:<project>/gate-<run id>.<gate id>` (`fact.core.tasks.gate_chat_name`), run by the project's chat workflow as any
chat (`fact.api.chat_starts`), on its own work branch, the gated run's branch only read (`fact.api.run_start_internal`).
The person's first message, the one Chat sends with the click or their own, starts a new run on the gate's context
(`fact.api.gate_chat_context`), and a chat run still open takes their next messages.

Its proposal is the gate's answer, or whatever a chat may end in (`fact.core.proposal`), and it ends with its gate
(`fact.api.gate_chat_ends`).
"""

from dataclasses import dataclass

from fact.api.failed_questions import still_asks
from fact.api.human_needs import options_of
from fact.api.internal_tasks import InternalTaskExistsError, create_internal_task
from fact.api.mirror.store import find
from fact.core.chat_questions import numbered_options
from fact.core.db import roll_back
from fact.core.enums import RunStatus, StepExecutor, StepStatus
from fact.core.gate_details import GateDetails, gate_details
from fact.core.models import Project, Run, Step
from fact.core.notification_titles import task_name
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import gate_chat_name, gate_of_chat, internal_key
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class Gate:
    """A gate of a run, from its gate step: its id, whether it is still open, and what it asks."""

    run: Run
    step: Step
    gate_id: str
    is_open: bool  # it waits for its answer, from its run or, once that failed, for the task's next one

    @property
    def details(self) -> GateDetails:
        return gate_details(self.step.outputs)

    @property
    def question(self) -> str:
        """What it asks, as its card shows it: a question's options numbered under it."""
        listed = numbered_options(options_of(self.details))
        return "\n\n".join(filter(None, [self.details.summary, listed]))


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
    waits = run.status != RunStatus.FINISHED or await still_asks(session, run_id, gate_id)
    return Gate(run, step, gate_id, is_open=waits and step.status != StepStatus.FINISHED)


def chat_key(project: str, run_id: str, gate_id: str) -> str:
    return internal_key(project, gate_chat_name(run_id, gate_id))


async def project_of(session: AsyncSession, run: Run) -> str:
    """Return the gated run's project, whose task the chat is."""
    project = await session.get(Project, run.project_id)
    if project is None:  # a run's project is never deleted while it is referenced
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Run {run.id} names no project")
    return project.name


async def gate_of_key(session: AsyncSession, project: str, key: str) -> Gate:
    """Return the gate the chat task `key` of `project` is about; 404 when it names none of that project."""
    named = gate_of_chat(key)
    if named is not None and key == chat_key(project, *named):
        gate = await find_gate(session, *named)
        if await project_of(session, gate.run) == project:
            return gate
    raise HTTPException(status.HTTP_404_NOT_FOUND, f"{project} has no chat {key}")


async def chat_task(session: AsyncSession, gate: Gate) -> MirroredTask:
    """Return the gate's chat task, created (and committed) when it has none yet."""
    project = await project_of(session, gate.run)
    key = chat_key(project, gate.run.id, gate.gate_id)
    if (row := await find(session, key)) is not None:
        return row
    about = await find(session, gate.run.task_key)
    try:
        return await create_internal_task(
            session,
            project,
            gate_chat_name(gate.run.id, gate.gate_id),
            title=task_name(gate.run.task_key, about.title if about else None),
            body="",
            work_type="chore",
        )
    except InternalTaskExistsError, IntegrityError:
        await roll_back(session, gate.run, gate.step)  # another Chat created it meanwhile: take that one
    if (row := await find(session, key)) is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Could not create the gate's chat")
    return row
