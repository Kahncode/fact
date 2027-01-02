"""
`POST /runs/{id}/slot`: a run gives its pool slot back before a long wait, or asks for one once it has work again.

The worker's `record_run_slot` control activity calls it (`fact.sdk.slots`); after the response the project's free
slots are filled (`start_ready`): a freed slot goes to the oldest run asking for one, else to the next task, and a run
asking gets one at once when a slot is free, in the pool that takes it. A run a person waits on (`past_cap`: an
interactive session resuming, as onboarding and planning do) holds one at once, past the cap, as its start did: in the
highest of its project's pools with its harnesses, connected and not paused. The answer names the pool of the slot it holds. Both are
idempotent, so an activity's retry changes nothing more.

`GET /runs/{id}/pool-hold`: before a step that needs the runner, the run's `read_pool_hold` activity asks whether its
pool is paused for it (`fact.api.run_holds`); held, the run gives its slot and workspace back and asks for a slot,
which `start_next` grants once the pause ends (`fact.sdk.pool_holds`).

Both take the harnesses the run's next session can use, of which it runs on one: a pool where all of those are paused
holds it, and a slot request keeps them until it is granted. Without them (a step that runs no agent, an older worker)
only the pool's own pause holds a run holding its slot.
"""

from http import HTTPStatus
from typing import Annotated

from fact.api import capacity, slots
from fact.api.auth import RUNNER
from fact.api.auth.policy import runner
from fact.api.auth.scope import require_run_pool
from fact.api.deps import get_session
from fact.api.lookups import run_or_404
from fact.api.pool_loads import pool_loads, record_grant
from fact.api.pools import run_pools
from fact.api.run_holds import run_hold
from fact.api.scheduler import start_ready
from fact.api.version_needs import run_needs
from fact.core.enums import RunStatus
from fact.core.harness_needs import MAX_OPTIONS, HarnessOption, SessionNeed
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run
from fact.core.pool_choice import pick_past_cap, usable
from fact.core.pool_pause import PoolHoldAnswer
from fact.core.pools import find_pool
from fact.core.scheduler import Hold
from fact.core.settings import Settings
from fact.core.slot_grants import GrantedPool
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]


Harnesses = Annotated[tuple[HarnessOption, ...], Field(min_length=1, max_length=MAX_OPTIONS)]


_HARNESSES: TypeAdapter[SessionNeed] = TypeAdapter(Harnesses)


class SlotChange(BaseModel):
    ask: bool  # True: the run asks for a slot (`wants_slot`); False: it gives its slot back
    past_cap: bool = False  # asking: a person waits on the run, so it holds a slot at once, past the pool's cap
    harnesses: Harnesses | None = None  # asking: those its next session can use; None: it does not say


class RunSlot(BaseModel):
    run_id: str
    holds_slot: bool  # the run holds a slot
    granted: GrantedPool | None = None  # the pool it holds it in: its next workspace is prepared there
    wants_slot: bool  # it asks for one: `start_next` grants it with the `slot_granted` signal


async def _hold_past_cap(settings: Settings, session: AsyncSession, run: Run) -> None:
    """
    Give a run holding no slot one at once, of the pool a run past the cap takes (`pick_past_cap`).

    When no pool has the harnesses it needs, it asks for one instead, which `start_next` grants once one does.
    """
    loads = await pool_loads(session, await run_pools(settings, session, run))
    pools = usable(loads, built_in=run.built_in, kept=run.kept_pool)
    picked = pick_past_cap(pools, await run_needs(session, run))
    if picked.hold == Hold.HARNESS:
        run.wants_slot_at = run.wants_slot_at or utcnow()
        return
    if picked.pool is not None:
        run.pool = picked.pool.pool
        await record_grant(session, picked.pool.pool, utcnow())
    slots.clear(run)
    run.holds_slot = True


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
            slots.clear(run)
        elif not run.holds_slot:
            if body.harnesses is not None:
                run.slot_harnesses = [each.model_dump(mode="json") for each in body.harnesses]
            if body.past_cap:
                await _hold_past_cap(settings, session, run)
            else:
                run.wants_slot_at = run.wants_slot_at or utcnow()
    granted = await _granted(settings, session, run) if body.ask and run.holds_slot else None
    out = RunSlot(run_id=run.id, holds_slot=run.holds_slot, granted=granted, wants_slot=run.wants_slot_at is not None)
    project = await session.scalar(select(Project.name).where(Project.id == run.project_id))
    await session.commit()
    if run.holds_slot and not held and run.pool is not None:  # past the cap: no new task is given that free slot too
        await capacity.take(session, run.pool, utcnow())
    if project is not None and run.status != RunStatus.FINISHED:
        background.add_task(start_ready, request.app.state, project)
    return out


def _read_harnesses(said: str | None) -> SessionNeed | None:
    """Read the `harnesses` query, a JSON array; 422 when it is none."""
    try:
        return _HARNESSES.validate_json(said) if said is not None else None
    except ValidationError as exc:
        raise HTTPException(HTTPStatus.UNPROCESSABLE_CONTENT, f"`harnesses` is no list of harnesses: {exc}") from exc


@router.get("/runs/{run_id}/pool-hold", dependencies=[RUNNER, runner(run=True)])
async def read_pool_hold(
    run_id: str, request: Request, session: Session, harnesses: Annotated[str | None, Query()] = None
) -> PoolHoldAnswer:
    """
    Say what holds the run before its next step that needs the runner: what pauses its pool; none when it may go on.

    `harnesses`: as JSON, those the step's session can use (`HarnessOption`), as a slot request names them.
    """
    run = await run_or_404(session, run_id)
    await require_run_pool(request, session, run)
    return PoolHoldAnswer(hold=await run_hold(request.app.state.settings, session, run, _read_harnesses(harnesses)))
