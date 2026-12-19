"""
Which of a runner's runs have ended, so it removes the workspaces they left.

`docs/spec/upgrades.md`, What a drained version leaves. `POST /api/v1/runner/ended-runs` (`runner`, pool tokens
only: the factory's own credential serves no pool) takes the ids of the runs a runner holds a workspace of (a folder,
a container, a volume) and answers, with the API's time, those of them that have ended (`finished`, with an end time)
and when. A run of a pool none of its tokens is for is left out, as is an unknown id or a run still open: a runner
learns of its own pools' runs only, and keeps whatever the answer does not name. The runner has no database; it asks
only about what it holds, so the answer never grows with the factory's history.
"""

from datetime import UTC, datetime
from typing import Annotated

from fact.api.auth import RUNNER
from fact.api.auth.policy import runner
from fact.api.auth.scope import require_run_pool
from fact.api.deps import get_session
from fact.core.enums import RunStatus
from fact.core.models import Run
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[RUNNER, runner(pool=True)])
Session = Annotated[AsyncSession, Depends(get_session)]
MAX_RUNS = 500  # ids in one call: a runner asks in batches


class EndedRunsIn(BaseModel):
    run_ids: list[Annotated[str, Field(min_length=1, max_length=32)]] = Field(max_length=MAX_RUNS)


class EndedRun(BaseModel):
    run_id: str
    ended_at: datetime


class EndedRunsOut(BaseModel):
    now: datetime  # the API's time: the runner compares every end with it, never with its own clock
    runs: list[EndedRun]


async def _own(request: Request, session: AsyncSession, run: Run) -> bool:
    try:
        await require_run_pool(request, session, run)
    except HTTPException:
        return False  # a run of another pool: never named to this runner
    return True


@router.post("/runner/ended-runs")
async def ended_runs(body: EndedRunsIn, request: Request, session: Session) -> EndedRunsOut:
    """Name those of the given runs that are the runner's pools' and have ended, with when."""
    ids = sorted(set(body.run_ids))
    found = (
        await session.scalars(
            select(Run).where(Run.id.in_(ids), Run.status == RunStatus.FINISHED, Run.ended_at.is_not(None))
        )
        if ids
        else []
    )
    runs = [
        EndedRun(run_id=run.id, ended_at=_utc(run.ended_at))
        for run in found
        if run.ended_at is not None and await _own(request, session, run)
    ]
    return EndedRunsOut(now=datetime.now(UTC), runs=sorted(runs, key=lambda r: r.run_id))


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)  # SQLite returns naive UTC
