"""What `POST /runs/{run_id}/steps` and `PATCH /steps/{step_id}` check and look up (`fact.api.routers.runs`)."""

from fact.api.gate_chats import close_chats
from fact.api.run_schemas import StepCreate, StepUpdate
from fact.core.artifacts import InvalidArtifactKeyError, run_prefix, validate_key
from fact.core.enums import StepExecutor, StepStatus
from fact.core.models import Step
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


def require_own_refs(run_id: str, body: StepUpdate) -> None:
    """Refuse (422) an artifact ref (log, transcript, changes) outside `runs/<the step's run>/`: no other run's file."""
    prefix = run_prefix(run_id) + "/"
    refs = (("log_ref", body.log_ref), ("transcript_ref", body.transcript_ref), ("changes_ref", body.changes_ref))
    for field, ref in refs:
        if ref is None:
            continue
        try:
            validate_key(ref)
        except InvalidArtifactKeyError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{field}: {exc}") from exc
        if not ref.startswith(prefix):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{field} must be under {prefix}")


def initial_status(body: StepCreate) -> StepStatus:
    return StepStatus.RUNNING if body.started_at else StepStatus.QUEUED


async def existing_step(session: AsyncSession, run_id: str, body: StepCreate) -> Step | None:
    query = select(Step).where(Step.run_id == run_id, Step.stage_id == body.stage_id, Step.attempt == body.attempt)
    return await session.scalar(query)


async def answered_gate_chats(session: AsyncSession, step: Step, was: str) -> list[str]:
    """Close the chat of a gate whose step just finished (`fact.api.gate_chats`); return its open runs to stop."""
    gate_id = (step.outputs or {}).get("gate_id")
    if step.executor != StepExecutor.GATE or step.status != StepStatus.FINISHED or was == StepStatus.FINISHED:
        return []
    return [chat.id for chat in await close_chats(session, step.run_id, gate_id)] if isinstance(gate_id, str) else []
