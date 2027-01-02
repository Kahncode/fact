"""
A runner's connection (`runner` routes): its heartbeat, and revoking its own token.

`PUT /api/v1/runner/heartbeat`: a runner advertises its live capacity, every `HEARTBEAT_S`. The body names its machine
and, for each pool it serves, its machine's slots and how many are free, the ids of the runs holding its slots, its fact version
and how each harness the machine runs signs in (`subscription`, `api key` or `missing`, never a value): no usage, as usage pauses
a pool apart (`PUT /pools/{project}/{pool}/pause`, `fact.api.routers.pool_pauses`). The API keeps it
(`fact.api.capacity`) and, for each pool whose capacity came back (no free slot advertised by a connected runner before,
some now), calls `start_ready` after the response, so the next task starts without waiting for a foreman pass. It does the
same for a hold that ended by itself since the last heartbeat (`_holds_ended`): a pool's pause, or one of its harnesses', at its time, a project's
daily budget at 00:00 UTC; and when what the machine signs in with changes, as a run may wait for a pool that has its
harness (`fact.core.pool_choice`). For each pool this
machine was not connected to, whose hold it starts or stops saying, or where its harnesses sign in otherwise, it keeps its project's stored problems
(`fact.api.project_problem_inbox.keep_soon`): another runner that works makes a runner's problem a warning, and machines
that sign in differently are one (`sign_ins_differ`). A pool
token reaches only its own pool (a runner sending several, theirs) and names its machine in `X-Fact-Machine-Id`,
which must be the body's. The answer says what holds each pool the body names and where its runs stand
(`fact.api.runner_runs`), for `fact runner status`. The pools of the call's revoked tokens are left out of what it records; a token's first heartbeat binds it to that machine (`pool_tokens.bind`), and from then on a
call with it from another machine is refused (403).
A machine not connected to a pool before (its first heartbeat there, or back after `GONE_AFTER`) sends a `project` hint
of the pool's project down `/stream`, so Settings' Runners and Connect a runner see it connect at once; so does a
change of its `serving_state` (its project loaded, failed, or its workers stopped) or of what it signs in with.

`DELETE /api/v1/runner/heartbeat`: the runner stopped (`fact runner stop`), so it shows disconnected at once instead of
after `GONE_AFTER`; its next heartbeat connects it again.

`DELETE /api/v1/runner/token`: revokes the pool token sent as the Bearer token, and that one alone (404 when it is revoked
already; `fact runner leave` and `uninstall`), so the runner is listed no more.
"""

from collections.abc import Sequence
from datetime import datetime
from http import HTTPStatus
from typing import Annotated

from fact.api import audit, capacity, harness_pauses, pool_pauses
from fact.api.auth import RUNNER, pool_tokens
from fact.api.auth.authenticator import Caller
from fact.api.auth.policy import runner
from fact.api.deps import get_session
from fact.api.event_topics import ChangeEvent, ChangeType
from fact.api.project_problem_inbox import keep_soon
from fact.api.runner_runs import PoolStanding, pool_standings
from fact.api.scheduler import start_ready
from fact.core.auth_models import PoolToken
from fact.core.budget import day_start
from fact.core.capacity import RunnerSeen
from fact.core.harness_pauses import HarnessPause
from fact.core.model_columns import utcnow
from fact.core.models import Project
from fact.core.pool_pause import PoolPause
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
    pools: list[PoolStanding] = Field(default_factory=list)  # each pool of the body: its pause and its runs


async def _hint_changed(request: Request, session: AsyncSession, pools: list[str]) -> None:
    """Send a `project` hint of each project owning one of `pools`, which this machine just joined or left."""
    owners = {pool_owner(p) for p in pools} - {""}
    if not owners:
        return
    broker = request.app.state.broker
    for project_id, name in await session.execute(select(Project.id, Project.name).where(Project.name.in_(owners))):
        broker.publish(ChangeEvent(type=ChangeType.PROJECT, id=str(project_id), project=name))


async def _check_caller(request: Request, session: AsyncSession, body: RunnerHeartbeatIn) -> None:
    """
    Refuse another machine or another pool's slots; bind the caller's tokens not bound yet to its machine.

    The pools of its revoked tokens leave the body: the runner advertises them until it dropped them.
    """
    caller: Caller | None = getattr(request.state, "caller", None)
    if caller is None or caller.pools is None:
        return
    if caller.machine_id != body.machine_id:
        raise HTTPException(HTTPStatus.FORBIDDEN, "a runner advertises only its own machine")
    body.pools = [p for p in body.pools if p.pool not in caller.revoked_pools]
    if others := sorted({p.pool for p in body.pools} - caller.pools):
        held = ", ".join(sorted(caller.pools))
        raise HTTPException(HTTPStatus.FORBIDDEN, f"tokens of pools {held} cannot advertise {', '.join(others)}")
    for token_id in caller.token_ids:  # another machine's lookups from before the binding are no longer good
        request.app.state.auth.seen_pool_tokens.drop(token_id, keep_machine=body.machine_id)
    if elsewhere := await pool_tokens.bind(session, list(caller.token_ids), body.machine_id):
        token = elsewhere[0]  # another machine's first heartbeat bound it a moment before
        raise HTTPException(HTTPStatus.FORBIDDEN, str(pool_tokens.OtherMachineError(token.name, token.pool)))


def _changed(body: RunnerHeartbeatIn, before: dict[str, list[RunnerSeen]]) -> list[str]:
    """Return the pools this machine was not connected to, or whose project it now loads, serves or lost."""
    states = {
        pool: runner.serving_state
        for pool, runners in before.items()
        for runner in runners
        if runner.machine_id == body.machine_id
    }
    return [p.pool for p in body.pools if p.pool not in states or states[p.pool] != p.serving_state]


def _holds_ended(
    pauses: Sequence[PoolPause | HarnessPause], pools: list[str], before: dict[str, list[RunnerSeen]], now: datetime
) -> set[str]:
    """
    Return the projects of `pools` a hold stopped holding by itself since the last heartbeat, of any connected runner.

    `before` is each pool's connected runners before this heartbeat, so the first one after the end finds it and no
    later one does. A pool or project with none is left out: its capacity comes back with this heartbeat.
    """
    pool_seen = {pool: max(r.last_seen for r in before[pool]) for pool in pools if before.get(pool)}
    ended = {pool_owner(pool) for pool in pool_pauses.ended_since(pauses, pool_seen, now)}
    owners = {pool_owner(pool) for pool in pools}
    seen_today = {pool_owner(p) for p, runners in before.items() if any(r.last_seen >= day_start(now) for r in runners)}
    return ended | ({pool_owner(pool) for pool in before} & owners) - seen_today


def _signs_in_otherwise(before: list[RunnerSeen], machine_id: str, now: capacity.PoolSlots) -> bool:
    """Whether the pool may have other harnesses: the machine connects to it, or what it signs in with changed."""
    was = next((runner for runner in before if runner.machine_id == machine_id), None)
    lacked = None if was is None else (was.harness_sign_ins, was.secrets_missing)
    return lacked != (now.harness_sign_ins, now.secrets_missing)


def _turned(before: list[RunnerSeen], machine_id: str, now: capacity.PoolSlots) -> bool:
    """Whether the machine connects to the pool, starts or stops holding its slots there, or signs in otherwise."""
    was = next((runner for runner in before if runner.machine_id == machine_id), None)
    return was is None or bool(was.hold) != bool(now.hold) or was.harness_sign_ins != now.harness_sign_ins


@router.put("/runner/heartbeat", dependencies=[RUNNER, runner(pool=True)])
async def runner_heartbeat(
    body: RunnerHeartbeatIn, request: Request, session: Session, background: BackgroundTasks
) -> RunnerHeartbeatOut:
    """Record the runner's free slots on each pool it serves; fill each project whose capacity came back or hold ended."""
    await _check_caller(request, session, body)
    now = utcnow()
    before = await capacity.connected(session, now)
    woke = await capacity.record(session, body.machine_id, body.pools, now)
    pauses = await pool_pauses.stored(session, [p.pool for p in body.pools])
    harnesses = await harness_pauses.stored(session, [p.pool for p in body.pools])
    ended = _holds_ended([*pauses, *harnesses], [p.pool for p in body.pools], before, now)
    gained = {p.pool for p in body.pools if _signs_in_otherwise(before.get(p.pool, []), body.machine_id, p)}
    await _hint_changed(request, session, [*_changed(body, before), *gained])
    for owner in sorted({pool_owner(p) for p in {*woke, *gained}} | ended):
        background.add_task(start_ready, request.app.state, owner)
    if turned := [p.pool for p in body.pools if _turned(before.get(p.pool, []), body.machine_id, p)]:
        state = request.app.state
        background.add_task(keep_soon, state.settings, state.sessions, [pool_owner(p) for p in turned])
    runs = {p.pool: p.runs for p in body.pools}
    return RunnerHeartbeatOut(woke=woke, pools=await pool_standings(request.app.state.settings, session, pauses, runs))


@router.delete("/runner/heartbeat", status_code=HTTPStatus.NO_CONTENT, dependencies=[RUNNER, runner(pool=True)])
async def runner_stopped(request: Request, session: Session, background: BackgroundTasks) -> Response:
    """Count the caller's machine as gone from its pools now: its runner was stopped."""
    caller: Caller | None = getattr(request.state, "caller", None)
    if caller is None or caller.pools is None or caller.machine_id is None:
        raise HTTPException(HTTPStatus.BAD_REQUEST, "only a pool token says that a runner stopped")
    await capacity.stopped(session, caller.machine_id, caller.pools)
    await _hint_changed(request, session, sorted(caller.pools))
    for owner in sorted({pool_owner(p) for p in caller.pools}):  # a pool may have a harness only it lacked
        background.add_task(start_ready, request.app.state, owner)
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.delete("/runner/token", status_code=HTTPStatus.NO_CONTENT, dependencies=[RUNNER, runner(pool=True)])
async def revoke_own_token(request: Request, session: Session) -> Response:
    """Revoke the pool token this call came with (its Bearer token), and no other."""
    caller: Caller | None = getattr(request.state, "caller", None)
    if caller is None or caller.pools is None:
        raise HTTPException(HTTPStatus.BAD_REQUEST, "only a pool token revokes itself")
    token_id = caller.bearer_token_id  # None: revoked already, and the call's other tokens are not its to revoke
    found = None if token_id is None else await session.get(PoolToken, token_id)
    if token_id is None or found is None or not await pool_tokens.revoke(session, found.pool, token_id):
        raise HTTPException(HTTPStatus.NOT_FOUND, "this pool token is revoked already")
    request.app.state.auth.seen_pool_tokens.drop(token_id)
    await audit.record(session, request, "pool.token_revoke", found.pool, detail={"token_id": token_id})
    await session.commit()
    return Response(status_code=HTTPStatus.NO_CONTENT)
