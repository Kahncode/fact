"""A run's outputs, one per run and key: read, checked against the run's project, and saved."""

from collections.abc import Sequence

from fact.api import analytics_runs
from fact.api.notification_resolve import output_recorded
from fact.api.repository_confirmations import outside_project
from fact.api.run_schemas import OutputIn, OutputOut
from fact.core.change_set_data import named_repositories
from fact.core.enums import OutputType
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run, RunOutputRow
from fact.core.run_output_keys import PROPOSAL_KEY, SETTLED_PROPOSALS
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession


async def outputs_by_run(session: AsyncSession, run_ids: Sequence[str]) -> dict[str, list[OutputOut]]:
    """Each run's outputs, oldest first, for the runs that have any."""
    if not run_ids:
        return {}
    query = select(RunOutputRow).where(RunOutputRow.run_id.in_(run_ids)).order_by(RunOutputRow.id)
    found: dict[str, list[OutputOut]] = {}
    for row in (await session.scalars(query)).all():
        found.setdefault(row.run_id, []).append(OutputOut.model_validate(row))
    return found


async def outside_repositories(session: AsyncSession, run: Run, body: OutputIn) -> list[str]:
    """Return the repositories a change set's PRs name that are none of the run's project's; [] for another output."""
    repos = named_repositories(body.data) if body.output_type == OutputType.CHANGE_SET else []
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


async def _output(session: AsyncSession, run_id: str, key: str) -> RunOutputRow | None:
    return await session.scalar(select(RunOutputRow).where(RunOutputRow.run_id == run_id, RunOutputRow.key == key))
