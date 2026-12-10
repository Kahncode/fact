"""
A runner pool's pause (`docs/spec/19-cloud.md`, A runner pool can be paused; `fact.api.pool_pauses`).

- `PUT /api/v1/pools/{project}/{pool}/pause` (`until`, `reason`; class `pool`, policy `pool_writer()`): a runner of
  the pool (keyed `<project>/<pool>`), with its pool token (the factory's own credential locally), until `until`; or a
  person, an admin of the pool's project or a factory admin, with no `until`: a person's pause has no end, it lasts
  until a person resumes the pool. A runner only moves `until` later: an earlier one, or any while a person's pause
  holds, leaves the stored pause as it is (`changed` false). Who set it is recorded: `runner <machine id>`, or
  `person <who>`. While it holds, `start_next` starts no new task in the pool nor in the pools its `blocks` names.
- `DELETE /api/v1/pools/{project}/{pool}/pause` (a person only: an admin of the pool's project or a factory admin):
  clears it, a runner's too, then calls `start_ready` for the pool and the pools it blocks, after the response.

Each keeps the pool's project's Inbox item of the pause (`pool_paused`, `fact.api.project_problems`) after the
response. The pause shows in `GET /api/v1/pools` and the scheduler preview (`PoolLoad.pause`).
"""

from datetime import datetime
from typing import Annotated

from fact.api import audit, pool_pauses
from fact.api.auth import POOL, USER
from fact.api.auth.authenticator import MACHINE_HEADER, Caller
from fact.api.auth.classes import AuthClass
from fact.api.auth.policy import pool_writer
from fact.api.authors import LOCAL_AUTHOR, author_of
from fact.api.deps import get_session
from fact.api.pools import all_pools
from fact.api.project_problems import keep_soon
from fact.api.scheduler import start_ready
from fact.core.pool_pause import PoolPause, blocked_by
from fact.core.pools import RunnerPoolSettings, find_pool, pool_key
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]


class PauseIn(BaseModel):
    until: datetime | None = None  # a runner's, required (an offset-less time is UTC); a person's pause has none
    reason: str = Field(min_length=1, max_length=2000)


class PauseSet(BaseModel):
    pause: PoolPause  # the pool's stored pause after the call
    changed: bool  # false: a runner's `until` was not later than the stored one, which stays


async def _defined(request: Request, session: AsyncSession, key: str) -> list[RunnerPoolSettings]:
    """Return every pool; 404 when none is `key`'s."""
    pools = await all_pools(request.app.state.settings, session)
    if find_pool(pools, key) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown runner pool: {key}")
    return pools


async def _setter(request: Request, session: AsyncSession) -> tuple[str, bool]:
    """Return who sets the pause, and whether only later: a runner's (or the factory's own) is; a person's is not."""
    caller: Caller | None = getattr(request.state, "caller", None)
    if caller is not None and caller.auth_class is AuthClass.USER:
        who = await author_of(request, session)  # a GitHub login, never an email
        return f"person {'signed in locally' if who == LOCAL_AUTHOR else who}", False
    machine = caller.machine_id if caller is not None and caller.machine_id else request.headers.get(MACHINE_HEADER)
    return f"runner {(machine or 'unnamed').strip()[:200]}", True


@router.put("/pools/{project}/{pool}/pause", dependencies=[POOL, pool_writer()])
async def pause_pool(  # noqa: PLR0913, PLR0917 - the route's parameters
    project: str, pool: str, body: PauseIn, request: Request, session: Session, background: BackgroundTasks
) -> PauseSet:
    """Pause the pool: a runner until `until`, only ever later; a person with no end."""
    key = pool_key(project, pool)
    await _defined(request, session, key)
    set_by, only_later = await _setter(request, session)
    if only_later and body.until is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "a runner pauses a pool until a time: send `until`")
    if not only_later and body.until is not None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "a person's pause has no end: send no `until`")
    pause, changed = await pool_pauses.set_pause(session, key, body.until, body.reason, set_by, only_later=only_later)
    if changed:  # a person's is recorded (a runner is no actor: nothing recorded)
        until = pause.paused_until.isoformat() if pause.paused_until is not None else None
        await audit.record(session, request, "pool.pause", key, detail={"until": until, "reason": body.reason})
        await session.commit()
        background.add_task(keep_soon, request.app.state.settings, request.app.state.sessions, [project])
    return PauseSet(pause=pause, changed=changed)


@router.delete(
    "/pools/{project}/{pool}/pause", status_code=status.HTTP_204_NO_CONTENT, dependencies=[USER, pool_writer()]
)
async def clear_pool_pause(
    project: str, pool: str, request: Request, session: Session, background: BackgroundTasks
) -> Response:
    """Clear the pool's pause, then fill it and the pools it blocks."""
    key = pool_key(project, pool)
    pools = await _defined(request, session, key)
    if await pool_pauses.clear(session, key):
        await audit.record(session, request, "pool.resume", key)
        await session.commit()
        for name in blocked_by(key, pools):
            background.add_task(start_ready, request.app.state, name)
        background.add_task(keep_soon, request.app.state.settings, request.app.state.sessions, [project])
    return Response(status_code=status.HTTP_204_NO_CONTENT)
