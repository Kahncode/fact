"""
A gate's chat (`docs/spec/asking-a-person.md`, Talking it through): a person talks a gate through with an agent.

A gate has one chat, its *chat task*: an internal task of the gated run's project,
`fact:<project>/gate-<run id>.<gate id>` (`fact.core.tasks.gate_chat_name`), whose workflow is fact's built-in `chat`.
Its runs are the project's own (`runs.built_in`: its pool, its cost, its people), in a light workspace of its
repositories on the chat's own work branch, the gated run's branch only read (`fact.api.run_start_internal`).
The person's first message, the one Chat sends with the click or their own, starts a new run on the gate's context
(`fact.api.gate_chat_context`), and a chat run still open takes their next messages.

It is a planning session, whose proposal is the gate's answer or a plan (`fact.core.proposal`), and ends with its gate
(`fact.api.gate_chat_ends`).
"""

from dataclasses import dataclass
from typing import Any

from fact.api.human_needs import options_of
from fact.api.internal_tasks import InternalTaskExistsError, create_internal_task
from fact.api.mirror.store import find
from fact.api.run_start import ACTIVE_STATUSES
from fact.core.builtin_workflows import GATE_CHAT_WORKFLOW
from fact.core.chat_questions import numbered_options
from fact.core.enums import RunStatus, StepExecutor, StepStatus
from fact.core.models import Project, Run, Step
from fact.core.notification_titles import task_name
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import gate_chat_name, internal_key
from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession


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
        """What it asks, as its card shows it: a question's options numbered under it."""
        listed = numbered_options(options_of(self.details))
        return "\n\n".join(filter(None, [str(self.details.get("summary") or ""), listed]))

    @property
    def human_need(self) -> str | None:
        need = self.details.get("human_need")
        return need if isinstance(need, str) else None

    def label(self, field: str) -> str | None:
        """Return the name its workflow gave one of a choice's two buttons (`field`), if any."""
        label = self.details.get(field)
        return label if isinstance(label, str) else None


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


def chat_key(project: str, run_id: str, gate_id: str) -> str:
    return internal_key(project, gate_chat_name(run_id, gate_id))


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


async def project_of(session: AsyncSession, run: Run) -> str:
    """Return the gated run's project, whose task the chat is."""
    project = await session.get(Project, run.project_id)
    if project is None:  # a run's project is never deleted while it is referenced
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Run {run.id} names no project")
    return project.name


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
            workflow=GATE_CHAT_WORKFLOW,
        )
    except InternalTaskExistsError, IntegrityError:
        await session.rollback()  # another Chat created it meanwhile: take that one
    if (row := await find(session, key)) is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Could not create the gate's chat")
    return row
