"""
A runner's connection (`runner` routes): its heartbeat, and revoking its own token.

`PUT /api/v1/runner/heartbeat`: a runner advertises its live capacity, every `HEARTBEAT_S`. The body names its machine
and, for each pool it serves, its machine's slots and how many are free, the ids of the runs holding its slots, its fact version
and the names of the secrets its project's harnesses reference that it lacks (never a value): no usage, as usage pauses
a pool apart (`PUT /pools/{project}/{pool}/pause`, `fact.api.routers.pool_pauses`). The API keeps it
(`fact.api.capacity`) and, for each pool whose capacity came back (no free slot advertised by a connected runner before,
some now), calls `start_ready` after the response, so the next task starts without waiting for a sync pass; for each pool that had
no connected runner before, it keeps its project's Inbox items of its problems (`no_runner` resolved,
`fact.api.project_problem_inbox.keep_soon`). A pool
token reaches only its own pool (a runner sending several, theirs) and names its machine in `X-Fact-Machine-Id`,
which must be the body's; a token's first heartbeat binds it to that machine (`pool_tokens.bind`), and from then on a
call with it from another machine is refused (403). A heartbeat of an onboarding project's pool answers the open
`connect` gate of its onboarding run after the response, its data the machine id (`fact.api.onboarding_connect`).
A machine not connected to a pool before (its first heartbeat there, or back after `GONE_AFTER`) sends a `project` hint
of the pool's project down `/stream`, so Settings' Runners and Connect a runner see it connect at once.

`DELETE /api/v1/runner/heartbeat`: the runner stopped (`fact runner stop`), so it shows disconnected at once instead of
after `GONE_AFTER`; its next heartbeat connects it again.

`DELETE /api/v1/runner/token`: revokes the pool token sent as the Bearer token, and that one alone (`fact runner leave`
and `uninstall`), so the runner is listed no more.
"""

from http import HTTPStatus
from typing import Annotated

from fact.api import audit, capacity
from fact.api.auth import RUNNER, pool_tokens
from fact.api.auth.authenticator import Caller
from fact.api.auth.policy import runner
from fact.api.deps import get_session
from fact.api.event_topics import ChangeEvent, ChangeType
from fact.api.onboarding_connect import answer_connect, onboarding_owners
from fact.api.project_problem_inbox import keep_soon
from fact.api.scheduler import start_ready
from fact.core.auth_models import PoolToken
from fact.core.model_columns import utcnow
from fact.core.models import Project
from fact.core.pools import pool_owner
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]
MAX_POOLS = 50


class RunnerHeartbeatIn(BaseModel):
    machine_id: str = Field(min_length=1, max_length=200)
    pools: list[capacity.PoolSlots] = Field(max_length=MAX_POOLS)


class RunnerHeartbeatOut(BaseModel):
    woke: list[str] = Field(default_factory=list)  # the pools whose capacity came back: `start_next` fills them now


async def _hint_changed(request: Request, session: AsyncSession, pools: list[str]) -> None:
    """Send a `project` hint of each project owning one of `pools`, which this machine just joined or left."""
    owners = {pool_owner(p) for p in pools} - {""}
    if not owners:
        return
    broker = request.app.state.broker
    for project_id, name in await session.execute(select(Project.id, Project.name).where(Project.name.in_(owners))):
        broker.publish(ChangeEvent(type=ChangeType.PROJECT, id=str(project_id), project=name))


async def _check_caller(request: Request, session: AsyncSession, body: RunnerHeartbeatIn) -> None:
    """Refuse another machine or another pool's slots; bind the caller's tokens not bound yet to its machine."""
    caller: Caller | None = getattr(request.state, "caller", None)
    if caller is None or caller.pools is None:
        return
    if caller.machine_id != body.machine_id:
        raise HTTPException(HTTPStatus.FORBIDDEN, "a runner advertises only its own machine")
    if others := sorted({p.pool for p in body.pools} - caller.pools):
        held = ", ".join(sorted(caller.pools))
        raise HTTPException(HTTPStatus.FORBIDDEN, f"tokens of pools {held} cannot advertise {', '.join(others)}")
    if elsewhere := await pool_tokens.bind(session, list(caller.token_ids), body.machine_id):
        token = elsewhere[0]  # another machine's first heartbeat bound it a moment before
        raise HTTPException(HTTPStatus.FORBIDDEN, str(pool_tokens.OtherMachineError(token.name, token.pool)))


@router.put("/runner/heartbeat", dependencies=[RUNNER, runner(pool=True)])
async def runner_heartbeat(
    body: RunnerHeartbeatIn, request: Request, session: Session, background: BackgroundTasks
) -> RunnerHeartbeatOut:
    """Record the runner's free slots on each pool it serves; fill each pool whose capacity came back."""
    await _check_caller(request, session, body)
    now = utcnow()
    before = await capacity.connected(session, now)
    woke = await capacity.record(session, body.machine_id, body.pools, now)
    arrived = [p.pool for p in body.pools if body.machine_id not in {r.machine_id for r in before.get(p.pool, [])}]
    await _hint_changed(request, session, arrived)
    for pool in woke:
        background.add_task(start_ready, request.app.state, pool)
    if joined := [p.pool for p in body.pools if not before.get(p.pool)]:
        state = request.app.state
        background.add_task(keep_soon, state.settings, state.sessions, [pool_owner(p) for p in joined])
    for project in await onboarding_owners(session, [p.pool for p in body.pools]):  # its runner is connected
        background.add_task(answer_connect, request.app.state, project, body.machine_id)
    return RunnerHeartbeatOut(woke=woke)


@router.delete("/runner/heartbeat", status_code=HTTPStatus.NO_CONTENT, dependencies=[RUNNER, runner(pool=True)])
async def runner_stopped(request: Request, session: Session) -> Response:
    """Count the caller's machine as gone from its pools now: its runner was stopped."""
    caller: Caller | None = getattr(request.state, "caller", None)
    if caller is None or caller.pools is None or caller.machine_id is None:
        raise HTTPException(HTTPStatus.BAD_REQUEST, "only a pool token says its runner stopped")
    await capacity.stopped(session, caller.machine_id, caller.pools)
    await _hint_changed(request, session, sorted(caller.pools))
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.delete("/runner/token", status_code=HTTPStatus.NO_CONTENT, dependencies=[RUNNER, runner(pool=True)])
async def revoke_own_token(request: Request, session: Session) -> Response:
    """Revoke the pool token this call came with (its Bearer token), and no other."""
    caller: Caller | None = getattr(request.state, "caller", None)
    if caller is None or not caller.token_ids or caller.pools is None:
        raise HTTPException(HTTPStatus.BAD_REQUEST, "only a pool token revokes itself")
    token_id = caller.token_ids[0]
    found = await session.get(PoolToken, token_id)
    if found is None or not await pool_tokens.revoke(session, found.pool, token_id):
        raise HTTPException(HTTPStatus.NOT_FOUND, "this pool token is revoked already")
    await audit.record(session, request, "pool.token_revoke", found.pool, detail={"token_id": token_id})
    await session.commit()
    return Response(status_code=HTTPStatus.NO_CONTENT)
