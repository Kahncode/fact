"""
`POST /runs/{id}/slot`: a run gives its pool slot back before a long wait, or asks for one once it has work again.

The worker's `record_run_slot` control activity calls it (`fact.sdk.slots`); after the response the run's pool is
filled (`start_project_pool`): a freed slot goes to the oldest run asking for one, else to the next task, and a run
asking gets one at once when a slot is free. A run a person waits on (`past_cap`: an interactive session resuming, as
onboarding and planning do) holds one at once, past its pool's cap, as its start did. Both are idempotent, so an
activity's retry changes nothing more.

`GET /runs/{id}/pool-hold`: before a step that needs the runner, the run's `read_pool_hold` activity asks whether its
pool's pause holds it (`fact.api.run_holds`); held, the run gives its slot and workspace back and asks for a slot,
which `start_next` grants once the pause ends (`fact.sdk.pool_holds`).
"""

from typing import Annotated

from fact.api.auth import RUNNER
from fact.api.auth.policy import runner
from fact.api.auth.scope import require_run_pool
from fact.api.deps import get_session
from fact.api.run_holds import run_hold
from fact.api.run_totals import lock_run
from fact.api.scheduler import start_project_pool
from fact.core.enums import RunStatus
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run
from fact.core.pool_pause import PoolHoldAnswer
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]


class SlotChange(BaseModel):
    ask: bool  # True: the run asks for a slot (`wants_slot`); False: it gives its slot back
    past_cap: bool = False  # asking: a person waits on the run, so it holds a slot at once, past the pool's cap


class RunSlot(BaseModel):
    run_id: str
    holds_slot: bool  # the run holds one of its pool's slots
    wants_slot: bool  # it asks for one: `start_next` grants it with the `slot_granted` signal


@router.post("/runs/{run_id}/slot", dependencies=[RUNNER, runner(run=True)])
async def change_slot(
    run_id: str, body: SlotChange, request: Request, session: Session, background: BackgroundTasks
) -> RunSlot:
    """Give the run's slot back (`ask: false`) or ask for one (`ask: true`); an ended run holds none and asks none."""
    if not await lock_run(session, run_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {run_id}")
    run = await session.get(Run, run_id)
    assert run is not None  # noqa: S101 - locked just above
    await require_run_pool(request, session, run)
    if run.status != RunStatus.FINISHED:
        if not body.ask:
            run.holds_slot, run.wants_slot_at = False, None
        elif body.past_cap:
            run.holds_slot, run.wants_slot_at = True, None
        elif not run.holds_slot and run.wants_slot_at is None:
            run.wants_slot_at = utcnow()
    out = RunSlot(run_id=run.id, holds_slot=run.holds_slot, wants_slot=run.wants_slot_at is not None)
    project = await session.scalar(select(Project.name).where(Project.id == run.project_id))
    await session.commit()
    if project is not None and run.status != RunStatus.FINISHED:
        background.add_task(start_project_pool, request.app.state, project)
    return out


@router.get("/runs/{run_id}/pool-hold", dependencies=[RUNNER, runner(run=True)])
async def read_pool_hold(run_id: str, request: Request, session: Session) -> PoolHoldAnswer:
    """Say what holds the run before its next step that needs the runner: its pool's pause; none when it may go on."""
    run = await session.get(Run, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {run_id}")
    await require_run_pool(request, session, run)
    return PoolHoldAnswer(hold=await run_hold(request.app.state.settings, session, run))
