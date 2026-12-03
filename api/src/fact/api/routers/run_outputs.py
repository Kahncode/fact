"""What a run produced: one output per run and key, recorded (and recorded again as it changes) by its steps."""

from collections.abc import Sequence
from typing import Annotated

from fact.api.auth import SERVICE, USER
from fact.api.auth.policy import project, service
from fact.api.auth.resolvers import by_run
from fact.api.deps import get_session
from fact.api.notification_resolve import output_recorded
from fact.api.run_schemas import OutputIn, OutputOut
from fact.core.models import Run, RunOutputRow, utcnow
from fastapi import APIRouter, Depends, HTTPException, Path, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]
Key = Annotated[str, Path(max_length=100)]


async def outputs_by_run(session: AsyncSession, run_ids: Sequence[str]) -> dict[str, list[OutputOut]]:
    """Each run's outputs, oldest first, for the runs that have any."""
    if not run_ids:
        return {}
    query = select(RunOutputRow).where(RunOutputRow.run_id.in_(run_ids)).order_by(RunOutputRow.id)
    found: dict[str, list[OutputOut]] = {}
    for row in (await session.scalars(query)).all():
        found.setdefault(row.run_id, []).append(OutputOut.model_validate(row))
    return found


@router.put("/runs/{run_id}/outputs/{name}", dependencies=[SERVICE, service()])
async def record_output(run_id: str, name: Key, body: OutputIn, session: Session) -> OutputOut:
    """
    Create the run's output `name`, or replace what it says: a step records it again as it changes (idempotent).

    A change set recorded `merged` or `closed` resolves the run's `prs_ready`.
    """
    if await session.get(Run, run_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {run_id}")
    return OutputOut.model_validate(await save_output(session, run_id, name, body))


async def save_output(session: AsyncSession, run_id: str, key: str, body: OutputIn) -> RunOutputRow:
    """Create the run's output `key` or replace what it says, and commit."""
    row = await _output(session, run_id, key)
    if row is None:
        row = RunOutputRow(run_id=run_id, key=key, **body.model_dump())
        session.add(row)
        try:
            await session.commit()
        except IntegrityError:  # the same output recorded at the same moment: update the row that won
            await session.rollback()
            row = await _output(session, run_id, key)
            if row is None:
                raise
        else:
            await output_recorded(session, run_id, body.output_type, body.state)
            await session.commit()
            return row
    for field, value in body.model_dump().items():
        setattr(row, field, value)
    row.updated_at = utcnow()
    await output_recorded(session, run_id, body.output_type, body.state)
    await session.commit()
    return row


@router.get("/runs/{run_id}/outputs", dependencies=[USER, project("read", by_run(), anonymous=True)])
async def list_outputs(run_id: str, session: Session) -> list[OutputOut]:
    if await session.get(Run, run_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {run_id}")
    return (await outputs_by_run(session, [run_id])).get(run_id, [])


@router.get("/runs/{run_id}/outputs/{name}", dependencies=[USER, project("read", by_run(), anonymous=True)])
async def get_output(run_id: str, name: Key, session: Session) -> OutputOut:
    """Read the run's output `name`, such as a planning session's `proposal`; 404 when the run has none."""
    if await session.get(Run, run_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {run_id}")
    row = await _output(session, run_id, name)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Run {run_id} has no output {name!r}")
    return OutputOut.model_validate(row)


async def _output(session: AsyncSession, run_id: str, key: str) -> RunOutputRow | None:
    return await session.scalar(select(RunOutputRow).where(RunOutputRow.run_id == run_id, RunOutputRow.key == key))
