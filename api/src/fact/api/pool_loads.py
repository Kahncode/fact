"""
Each runner pool's load: its runs against its cap, its connected runners, its pause, its harnesses' and when it was last given a run.

What `fact.core.pool_choice` picks a project's pool from. A run counts in the pool whose slot it holds, or last held
(`runs.pool`, chosen at each grant); only one holding a slot (`runs.holds_slot`: from its start until a long wait gives
it back, `fact.api.slots`) counts against the pool's `max_concurrent_runs`.
"""

from collections.abc import Sequence
from datetime import UTC, datetime

from fact.api.capacity import connected
from fact.api.harness_pauses import effective as paused_harnesses
from fact.api.pool_pauses import effective_pauses
from fact.api.run_counts import active_by_pool, held_by_pool
from fact.core.capacity import RunnerSeen, capacity_hold
from fact.core.db import changed_rows
from fact.core.pools import RunnerPoolSettings, pool_owner
from fact.core.scheduler import PoolLoad
from fact.core.scheduler_models import PoolGrant
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession


def _hold(pool: RunnerPoolSettings, runners: dict[str, list[RunnerSeen]]) -> str:
    """
    Why the pool's runners take no new run, its cap and pause aside; "" when they do.

    A `github` pool has no runners waiting for work: each run dispatches its own job, so its cap holds it, and no
    long-lived runner of its project's pools connected: the project's workflows run on those runners
    (`docs/spec/project-isolation.md`, Project isolation).
    """
    if pool.runner_workflow is None:
        return capacity_hold(pool.name, runners.get(pool.name, []))
    owner = pool_owner(pool.name)
    if any(pool_owner(key) == owner and seen for key, seen in runners.items()):
        return ""
    return f"no long-lived runner of project {owner}'s pools is connected to run the project's workflows"


async def pool_loads(session: AsyncSession, pools: Sequence[RunnerPoolSettings]) -> list[PoolLoad]:
    """Return the load of each of the (keyed) `pools`, in their order: every pool of each project among them."""
    names = [p.name for p in pools]
    active, held = await active_by_pool(session, names), await held_by_pool(session, names)
    runners = await connected(session, datetime.now(UTC), names)
    pauses = await effective_pauses(list(pools), session)
    harnesses = await paused_harnesses(session, names)
    grants = {g.pool: g.granted_at for g in await session.scalars(select(PoolGrant).where(PoolGrant.pool.in_(names)))}
    return [
        PoolLoad(
            pool=pool.name,
            project=pool_owner(pool.name),
            pool_type=pool.served_by,
            priority=pool.priority,
            max_concurrent_runs=pool.max_concurrent_runs,
            active=active.get(pool.name, 0),
            slots=held.get(pool.name, 0),
            granted_at=grants.get(pool.name),
            runners=runners.get(pool.name, []),
            hold=_hold(pool, runners),
            pause=pauses.get(pool.name),
            harness_pauses=[pause for pause in harnesses if pause.pool == pool.name],
        )
        for pool in pools
    ]


async def record_grant(session: AsyncSession, pool: str, at: datetime) -> None:
    """Record that `pool` was given a run at `at` (`PoolGrant`); the caller commits."""
    moved = await changed_rows(session, update(PoolGrant).where(PoolGrant.pool == pool).values(granted_at=at))
    if moved:
        return
    try:
        async with session.begin_nested():
            session.add(PoolGrant(pool=pool, granted_at=at))
    except IntegrityError:  # another start gave the pool its first run at the same moment
        return
