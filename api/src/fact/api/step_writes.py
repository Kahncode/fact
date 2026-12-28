"""What `POST /runs/{run_id}/steps` and `PATCH /steps/{step_id}` check and look up (`fact.api.routers.runs`)."""

from typing import Any

from fact.api.step_schemas import StepCreate, StepUpdate
from fact.core.artifacts import InvalidArtifactKeyError, run_prefix, validate_key
from fact.core.enums import StepStatus
from fact.core.models import Run, Step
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


def step_fields(run: Run, body: StepCreate) -> dict[str, Any]:
    """Return the step's columns: what `body` says, and its run's pool when it runs on a machine of it."""
    return body.model_dump() | {"pool": run.pool if body.machine_id is not None else None}


async def existing_step(session: AsyncSession, run_id: str, body: StepCreate) -> Step | None:
    query = select(Step).where(Step.run_id == run_id, Step.stage_id == body.stage_id, Step.attempt == body.attempt)
    return await session.scalar(query)
