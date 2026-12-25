"""What a run produced: one output per run and key, recorded (and recorded again as it changes) by its steps."""

from collections.abc import Sequence
from typing import Annotated

from fact.api import analytics_runs
from fact.api.auth import RUNNER, USER
from fact.api.auth.policy import project, runner
from fact.api.auth.resolvers import by_run
from fact.api.auth.scope import require_run_pool
from fact.api.deps import get_session
from fact.api.notification_resolve import output_recorded
from fact.api.repository_confirmations import outside_project
from fact.api.run_schemas import OutputIn, OutputOut
from fact.core.enums import OutputType
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run, RunOutputRow
from fact.core.run_output_keys import PROPOSAL_KEY, SETTLED_PROPOSALS
from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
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


@router.put("/runs/{run_id}/outputs/{key}", dependencies=[RUNNER, runner(run=True)])
async def record_output(run_id: str, key: Key, body: OutputIn, request: Request, session: Session) -> OutputOut:
    """
    Create the run's output `key`, or replace what it says: a step records it again as it changes (idempotent).

    A change set recorded `merged` or `closed` resolves the run's `prs_ready`. One naming a repository that is none of
    the project's is refused (403): a run gets no token to open a PR there.
    """
    if (run := await session.get(Run, run_id)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {run_id}")
    await require_run_pool(request, session, run)
    if outside := await outside_repositories(session, run, body):
        detail = f"not a repository of the run's project: {', '.join(outside)}"
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail)
    return OutputOut.model_validate(await save_output(session, run_id, key, body))


async def outside_repositories(session: AsyncSession, run: Run, body: OutputIn) -> list[str]:
    """Return the repositories a change set's PRs name that are none of the run's project's; [] for another output."""
    prs = body.data.get("prs") if body.output_type == OutputType.CHANGE_SET else None
    repos = [str(pr["repo"]) for pr in prs if isinstance(pr, dict) and "repo" in pr] if isinstance(prs, list) else []
    owner = await session.get(Project, run.project_id) if repos else None
    return await outside_project(session, owner, repos) if owner is not None else []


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
            await analytics_runs.change_set_merged(session, row, None)
            await session.commit()
            return row
    settled = row.state if row.key == PROPOSAL_KEY and row.state in SETTLED_PROPOSALS else None  # discarded, answered
    was = row.state
    for field, value in body.model_dump().items():
        setattr(row, field, value)
    if settled is not None:  # a turn of the cancelled run recorded after it does not bring it back
        row.state = settled
    row.updated_at = utcnow()
    await output_recorded(session, run_id, body.output_type, body.state)
    await analytics_runs.change_set_merged(session, row, was)
    await session.commit()
    return row


@router.get("/runs/{run_id}/outputs", dependencies=[USER, project("read", by_run(), anonymous=True)])
async def list_outputs(run_id: str, session: Session) -> list[OutputOut]:
    if await session.get(Run, run_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {run_id}")
    return (await outputs_by_run(session, [run_id])).get(run_id, [])


@router.get("/runs/{run_id}/outputs/{key}", dependencies=[USER, project("read", by_run(), anonymous=True)])
async def get_output(run_id: str, key: Key, session: Session) -> OutputOut:
    """Read the run's output `key`, such as a planning session's `proposal`; 404 when the run has none."""
    if await session.get(Run, run_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {run_id}")
    row = await _output(session, run_id, key)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Run {run_id} has no output {key!r}")
    return OutputOut.model_validate(row)


async def _output(session: AsyncSession, run_id: str, key: str) -> RunOutputRow | None:
    return await session.scalar(select(RunOutputRow).where(RunOutputRow.run_id == run_id, RunOutputRow.key == key))
