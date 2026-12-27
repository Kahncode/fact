"""
Each runner pool's live capacity: the free slots its connected runners advertise (`fact.core.capacity`).

A runner's heartbeat (`PUT /api/v1/runner/heartbeat`) records, for each pool it serves, how it runs it (`type`), its
slots and how many are free, the runs holding its slots, its fact version and how its harnesses sign in (`record`); it answers which pools' capacity came back (none advertised by a connected runner before, some now: a
run that left its machine, a runner connecting, coming back after `GONE_AFTER`, or Docker answering again), so
the route fills their projects (`start_ready`) without waiting for a sync pass. `start_next` starts a new task, and gives a run its slot back, only while
`connected` runners have a free slot. Each start and each grant `take`s one, a person's start included (it waits for
none, but uses one): a runner's capacity is what it advertised less
the starts given since, until its next heartbeat says again. A runner that says it stops (`stopped`) is gone at once.

A runner's slots are its machine's, shared by every pool it serves, and starts are per pool: two pools may each be
given the last one, and the second run waits on that machine for the next (`fact.worker.machine_slots`).
"""

from collections import defaultdict
from collections.abc import Collection
from datetime import datetime
from typing import Annotated

from fact.core.capacity import GONE_AFTER, RunnerSeen, ServingState, SignIn
from fact.core.pools import KEY_SEPARATOR, pool_owner
from fact.core.runner_models import RunnerHeartbeat
from fact.core.runner_settings import RunType
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import false, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

MAX_SLOTS = 1000
MAX_SECRETS = 100
MAX_HARNESSES = 20
RunId = Annotated[str, StringConstraints(min_length=1, max_length=32)]
# a name as a harness references it (an environment variable's), never a value
SecretName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$", max_length=200)]
HarnessName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]*$", max_length=50)]  # such as `claude-code`


class PoolSlots(BaseModel):
    pool: str = Field(min_length=1, max_length=200)
    slots: int = Field(ge=0, le=MAX_SLOTS)  # the workspaces the runner holds at most, of any pool
    free: int = Field(ge=0, le=MAX_SLOTS)  # how many it takes now
    hold: str | None = Field(default=None, max_length=2000)  # why it takes none (Docker down)
    serving_state: ServingState | None = None  # when the hold is that the runner does not run the pool's project
    type: RunType | None = None  # how the runner runs the pool, `docker` or `local`, as its heartbeat says
    version: str | None = Field(default=None, max_length=64)  # the runner's fact version
    runs: list[RunId] = Field(default_factory=list, max_length=MAX_SLOTS)  # the runs holding one of its slots
    # how each harness the machine runs signs in, never a value
    harness_sign_ins: dict[HarnessName, SignIn] = Field(default_factory=dict, max_length=MAX_HARNESSES)
    shared: bool = False  # other pools use the runner's slots too


def _connected(row: RunnerHeartbeat, now: datetime) -> bool:
    return not row.stopped and now - row.last_seen < GONE_AFTER


def _seen(row: RunnerHeartbeat) -> RunnerSeen:
    return RunnerSeen(
        machine_id=row.machine_id,
        slots=row.slots,
        free=max(row.free - row.taken, 0),
        last_seen=row.last_seen,
        hold=row.hold,
        serving_state=row.serving_state,
        type=row.type,
        version=row.version,
        runs=[str(r) for r in row.runs or []],
        harness_sign_ins=row.harness_sign_ins or {},
        shared=bool(row.shared),
        stopped=row.stopped,
    )


async def _rows(session: AsyncSession, pools: list[str] | None = None) -> list[RunnerHeartbeat]:
    query = select(RunnerHeartbeat).order_by(RunnerHeartbeat.pool, RunnerHeartbeat.machine_id)
    if pools is not None:
        query = query.where(RunnerHeartbeat.pool.in_(pools))
    return list(await session.scalars(query))


async def seen(session: AsyncSession) -> dict[str, list[RunnerSeen]]:
    """Return every runner of each pool that ever sent a heartbeat, connected or not, by machine id."""
    found: dict[str, list[RunnerSeen]] = defaultdict(list)
    for row in await _rows(session):
        found[row.pool].append(_seen(row))
    return dict(found)


async def connected(
    session: AsyncSession, now: datetime, pools: list[str] | None = None
) -> dict[str, list[RunnerSeen]]:
    """Return the connected runners (seen within `GONE_AFTER`) of each pool, or of `pools`, by machine id."""
    found: dict[str, list[RunnerSeen]] = defaultdict(list)
    for row in await _rows(session, pools):
        if _connected(row, now):
            found[row.pool].append(_seen(row))
    return dict(found)


async def connected_of(session: AsyncSession, now: datetime, projects: Collection[str]) -> dict[str, list[RunnerSeen]]:
    """Return the connected runners of each of `projects`, on any of its pools: one per pool and machine."""
    owned = (RunnerHeartbeat.pool.startswith(f"{name}{KEY_SEPARATOR}", autoescape=True) for name in sorted(projects))
    found: dict[str, list[RunnerSeen]] = defaultdict(list)
    for row in await session.scalars(select(RunnerHeartbeat).where(or_(false(), *owned))):
        if _connected(row, now):
            found[pool_owner(row.pool)].append(_seen(row))
    return dict(found)


def _advertised(rows: list[RunnerHeartbeat], pool: str, now: datetime) -> int:
    return sum(r.free for r in rows if r.pool == pool and _connected(r, now))


async def record(session: AsyncSession, machine_id: str, pools: list[PoolSlots], now: datetime) -> list[str]:
    """Record a runner's heartbeat; return the pools whose connected runners advertised no free slot before, some now."""
    names = [p.pool for p in pools]
    rows = await _rows(session, names)
    before = {name: _advertised(rows, name, now) for name in names}
    mine = {r.pool: r for r in rows if r.machine_id == machine_id}
    for slots in pools:
        row = mine.get(slots.pool)
        if row is None:
            row = RunnerHeartbeat(pool=slots.pool, machine_id=machine_id)
            session.add(row)
            rows.append(row)
        row.slots, row.free, row.taken = slots.slots, 0 if slots.hold else min(slots.free, slots.slots), 0
        row.last_seen, row.hold, row.type = now, slots.hold, slots.type
        row.version, row.runs, row.harness_sign_ins = slots.version, slots.runs, dict(slots.harness_sign_ins)
        row.shared, row.stopped, row.serving_state = slots.shared, False, slots.serving_state
    await session.commit()
    return [name for name in names if before[name] == 0 and _advertised(rows, name, now) > 0]


async def stopped(session: AsyncSession, machine_id: str, pools: frozenset[str]) -> None:
    """Count the runner of `machine_id` as gone from `pools` now, until it sends a heartbeat again."""
    for row in await _rows(session, sorted(pools)):
        if row.machine_id == machine_id:
            row.stopped = True
    await session.commit()


async def take(session: AsyncSession, pool: str, now: datetime) -> None:
    """Count a start against the connected runner of `pool` with the most free slots, until its next heartbeat."""
    rows = [r for r in await _rows(session, [pool]) if _connected(r, now) and r.free > r.taken]
    if rows:
        max(rows, key=lambda r: (r.free - r.taken, r.machine_id)).taken += 1
        await session.commit()
