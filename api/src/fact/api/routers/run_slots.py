"""
`POST /runs/{id}/slot`: a run gives its pool slot back before a long wait, or asks for one once it has work again.

The worker's `record_run_slot` control activity calls it (`fact.sdk.slots`); after the response the project's free
slots are filled (`start_ready`): a freed slot goes to the oldest run asking for one, else to the next task, and a run
asking gets one at once when a slot is free, in the pool that takes it. A run a person waits on (`past_cap`: an
interactive session resuming, as onboarding and planning do) holds one at once, past the cap, as its start did: in the
highest of its project's pools with its harnesses, connected and not paused. The answer names the pool of the slot it holds. Both are
idempotent, so an activity's retry changes nothing more.

`GET /runs/{id}/pool-hold`: before a step that needs the runner, the run's `read_pool_hold` activity asks whether its
pool's pause holds it (`fact.api.run_holds`); held, the run gives its slot and workspace back and asks for a slot,
which `start_next` grants once the pause ends (`fact.sdk.pool_holds`).
"""

from typing import Annotated

from fact.api import capacity
from fact.api.auth import RUNNER
from fact.api.auth.policy import runner
from fact.api.auth.scope import require_run_pool
from fact.api.deps import get_session
from fact.api.lookups import run_or_404
from fact.api.pool_loads import pool_loads, record_grant
from fact.api.pools import run_pools
from fact.api.run_holds import run_hold
from fact.api.scheduler import start_ready
from fact.api.version_needs import RunVersion, workflow_needs
from fact.core.enums import RunStatus
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run
from fact.core.pool_choice import pick_past_cap, usable
from fact.core.pool_pause import PoolHoldAnswer
from fact.core.pools import find_pool
from fact.core.scheduler import Hold
from fact.core.settings import Settings
from fact.core.slot_grants import GrantedPool
from fastapi import APIRouter, BackgroundTasks, Depends, Request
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
    holds_slot: bool  # the run holds a slot
    granted: GrantedPool | None = None  # the pool it holds it in: its next workspace is prepared there
    wants_slot: bool  # it asks for one: `start_next` grants it with the `slot_granted` signal


async def _hold_past_cap(settings: Settings, session: AsyncSession, run: Run) -> None:
    """
    Give the run a slot at once: the one it holds, else one of the pool a run past the cap takes (`pick_past_cap`).

    When no pool has the harnesses it needs, it asks for one instead, which `start_next` grants once one does.
    """
    if not run.holds_slot:
        loads = await pool_loads(session, await run_pools(settings, session, run))
        pools = usable(loads, built_in=run.built_in, kept=run.kept_pool)
        known = await workflow_needs(
            session, RunVersion(run.project_id, run.built_in, run.worker_version), run.workflow_type
        )
        picked = pick_past_cap(pools, known.of(run.choice))
        if picked.hold == Hold.HARNESS:
            run.wants_slot_at = run.wants_slot_at or utcnow()
            return
        if picked.pool is not None:
            run.pool = picked.pool.pool
            await record_grant(session, picked.pool.pool, utcnow())
    run.holds_slot, run.wants_slot_at = True, None


async def _granted(settings: Settings, session: AsyncSession, run: Run) -> GrantedPool | None:
    """Return the pool of the slot the run holds; one its project no longer declares, by its key alone."""
    if run.pool is None:
        return None
    pool = find_pool(await run_pools(settings, session, run), run.pool)
    return GrantedPool.of(pool) if pool is not None else GrantedPool(pool=run.pool)


@router.post("/runs/{run_id}/slot", dependencies=[RUNNER, runner(run=True)])
async def change_slot(
    run_id: str, body: SlotChange, request: Request, session: Session, background: BackgroundTasks
) -> RunSlot:
    """Give the run's slot back (`ask: false`) or ask for one (`ask: true`); an ended run holds none and asks none."""
    run = await run_or_404(session, run_id, lock=True)
    await require_run_pool(request, session, run)
    settings = request.app.state.settings
    held = run.holds_slot
    if run.status != RunStatus.FINISHED:
        if not body.ask:
            run.holds_slot, run.wants_slot_at = False, None
        elif body.past_cap:
            await _hold_past_cap(settings, session, run)
        elif not run.holds_slot and run.wants_slot_at is None:
            run.wants_slot_at = utcnow()
    granted = await _granted(settings, session, run) if body.ask and run.holds_slot else None
    out = RunSlot(run_id=run.id, holds_slot=run.holds_slot, granted=granted, wants_slot=run.wants_slot_at is not None)
    project = await session.scalar(select(Project.name).where(Project.id == run.project_id))
    await session.commit()
    if run.holds_slot and not held and run.pool is not None:  # past the cap: no new task is given that free slot too
        await capacity.take(session, run.pool, utcnow())
    if project is not None and run.status != RunStatus.FINISHED:
        background.add_task(start_ready, request.app.state, project)
    return out


@router.get("/runs/{run_id}/pool-hold", dependencies=[RUNNER, runner(run=True)])
async def read_pool_hold(run_id: str, request: Request, session: Session) -> PoolHoldAnswer:
    """Say what holds the run before its next step that needs the runner: its pool's pause; none when it may go on."""
    run = await run_or_404(session, run_id)
    await require_run_pool(request, session, run)
    return PoolHoldAnswer(hold=await run_hold(request.app.state.settings, session, run))
