"""
`PUT /api/v1/runner/heartbeat` (`runner`): a runner advertises its live capacity, every `HEARTBEAT_S`.

The body names its machine and, for each pool it serves, its slots and how many are free, with `paused_until` while
its harness account is inside its usage reserve (it then advertises no free slot). The API keeps it
(`fact.api.capacity`) and, for each pool whose capacity came back (no free slot advertised by a connected runner before,
some now), calls `start_ready` after the response, so the next task starts without waiting for a sync pass. A pool
token reaches only its own pool and names its machine in `X-Fact-Machine-Id`, which must be the body's.
"""

from datetime import datetime
from http import HTTPStatus
from typing import Annotated

from fact.api import capacity
from fact.api.auth import RUNNER
from fact.api.auth.authenticator import Caller
from fact.api.auth.policy import runner
from fact.api.deps import get_session
from fact.api.scheduler import start_ready
from fact.core.models import utcnow
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]
MAX_POOLS = 50


class RunnerHeartbeatIn(BaseModel):
    machine_id: str = Field(min_length=1, max_length=200)
    pools: list[capacity.PoolSlots] = Field(max_length=MAX_POOLS)
    paused_until: datetime | None = None  # its harness account is inside its usage reserve until then


class RunnerHeartbeatOut(BaseModel):
    woke: list[str] = Field(default_factory=list)  # the pools whose capacity came back: `start_next` fills them now


def _check_caller(request: Request, body: RunnerHeartbeatIn) -> None:
    caller: Caller | None = getattr(request.state, "caller", None)
    if caller is None or caller.pool is None:
        return
    if caller.machine_id != body.machine_id:
        raise HTTPException(HTTPStatus.FORBIDDEN, "a runner advertises only its own machine")
    if others := sorted({p.pool for p in body.pools} - {caller.pool}):
        raise HTTPException(HTTPStatus.FORBIDDEN, f"a token of pool {caller.pool} cannot advertise {', '.join(others)}")


@router.put("/runner/heartbeat", dependencies=[RUNNER, runner()])
async def runner_heartbeat(
    body: RunnerHeartbeatIn, request: Request, session: Session, background: BackgroundTasks
) -> RunnerHeartbeatOut:
    """Record the runner's free slots on each pool it serves; fill each pool whose capacity came back."""
    _check_caller(request, body)
    woke = await capacity.record(session, body.machine_id, body.pools, body.paused_until, utcnow())
    for pool in woke:
        background.add_task(start_ready, request.app.state, pool)
    return RunnerHeartbeatOut(woke=woke)
