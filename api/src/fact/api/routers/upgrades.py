"""
`/upgrade/runs` (`service`): what the control worker's cloud upgrade reads and records (`fact.api.upgrade_restarts`).

`GET /upgrade/runs` lists the runs on older versions and those it has not restarted yet; `POST .../restart` records
that it asks a run to stop (once: a repeat returns the first record), `PATCH .../restart` that it terminated the run
or started its task again. A breaking upgrade's row (`fact.api.breaking_upgrade`) is its own: neither call changes it.
"""

from typing import Annotated

from fact.api.auth import SERVICE
from fact.api.auth.policy import service
from fact.api.deps import get_session
from fact.api.upgrade_restarts import (
    BREAKING,
    RestartIn,
    RestartOut,
    RestartUpdate,
    UpgradeRunsOut,
    restart_out,
    upgrade_runs,
)
from fact.core.model_columns import utcnow
from fact.core.models import Run
from fact.core.version_models import UpgradeRestart
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[SERVICE, service()])

Session = Annotated[AsyncSession, Depends(get_session)]


@router.get("/upgrade/runs")
async def list_upgrade_runs(request: Request, session: Session) -> UpgradeRunsOut:
    """Return the open runs pinned to an older version than the API's, and the runs stopped but not restarted yet."""
    sha, _ = request.app.state.factory_version
    return await upgrade_runs(session, sha)


@router.post("/upgrade/runs/{run_id}/restart")
async def record_restart(run_id: str, body: RestartIn, session: Session) -> RestartOut:
    """Record that the upgrade asks the run to stop, to start its task again; a repeat returns the first record."""
    if await session.get(Run, run_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {run_id}")
    found = await session.get(UpgradeRestart, run_id)
    if found is None:
        found = UpgradeRestart(run_id=run_id, cause=body.cause, stop_at=utcnow())
        session.add(found)
        try:
            await session.commit()
        except IntegrityError:  # recorded at the same moment by another call: that one stands
            await session.rollback()
            found = await session.get(UpgradeRestart, run_id)
            assert found is not None  # noqa: S101 - its insert is what broke the key
    return restart_out(found)


@router.patch("/upgrade/runs/{run_id}/restart")
async def update_restart(run_id: str, body: RestartUpdate, session: Session) -> RestartOut:
    """Record that the run was terminated (`forced`) or that its task started again or will not (`done`)."""
    found = await session.get(UpgradeRestart, run_id)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No upgrade restart for run: {run_id}")
    if found.cause == BREAKING:  # the breaking upgrade terminates it and starts its task again itself
        return restart_out(found)
    now = utcnow()
    if body.forced and found.forced_at is None:
        found.forced_at = now
    if body.done and found.done_at is None:
        found.done_at, found.note = now, body.note
    out = restart_out(found)
    await session.commit()
    return out
