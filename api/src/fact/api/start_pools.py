"""
The pool a start runs on, picked among its project's as the run starts (`fact.core.pool_choice`).

Only a pool with the harnesses its run needs is considered (`fact.api.start_placement` reads them once the workflow is
known). The scheduler's start (`scheduled`, a scoring or benchmark run) takes the pool a slot is free in, and is refused (409)
when none has one. A person's start, and a chat's, runs past the cap: it takes the highest connected pool that is not
paused. A restart takes none: it asks for a slot, and `start_next` picks its pool as it grants one. A built-in
workflow's start never takes a `github` pool, whose job loads the project's own version alone.

A start kept to one pool (`FoundTask.kept_pool`) is offered that one alone. A person's then waits for it while it is
paused or has no runner (`must_wait`): it asks for a slot as a restart does.
"""

from dataclasses import dataclass

from fact.api.pool_loads import pool_loads
from fact.api.run_start import FoundTask
from fact.core.harness_needs import Needs
from fact.core.pool_choice import fits, pause_for, pick, pick_past_cap, runner_hold, serves, undeclared_pool, usable
from fact.core.pools import RunnerPoolSettings, find_pool
from fact.core.project_config import project_pools
from fact.core.scheduler import PoolLoad
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class Prepared:
    """A session prepared while its person typed (`fact.api.prepared_sessions`): the run's id, and its workspace's pool."""

    run_id: str
    pool: str | None = None


def start_pools(found: FoundTask) -> list[RunnerPoolSettings]:
    """Return the pools the start may run on, keyed, the highest priority first; 409 when its workflow can use none."""
    pools = project_pools(found.ref.name, found.config)
    able = [p for p in pools if not (found.built_in and p.runner_workflow is not None)]
    if not able:
        detail = (
            f"project {found.ref.name} runs on `github` pools alone ({', '.join(p.name for p in pools)}), where fact's"
            " built-in workflows cannot run yet"
        )
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    if found.kept_pool is None:
        return able
    if not (kept := [p for p in able if p.name == found.kept_pool]):
        raise HTTPException(status.HTTP_409_CONFLICT, undeclared_pool(found.kept_pool))
    return kept


async def start_loads(session: AsyncSession, found: FoundTask) -> list[PoolLoad]:
    """Return the loads of the pools the start may use, read with every pool of its project (a `github` one's needs them)."""
    loads = await pool_loads(session, project_pools(found.ref.name, found.config))
    return usable(loads, built_in=found.built_in, kept=found.kept_pool)


def must_wait(found: FoundTask, loads: list[PoolLoad], needs: Needs) -> bool:
    """Whether the one pool the start is kept to is paused for it or has no runner; never for a start by priority."""
    if found.kept_pool is None:
        return False
    return not any(serves(load) and pause_for(load, needs, kept=True) is None for load in loads)


def pick_prepared(found: FoundTask, loads: list[PoolLoad], needs: Needs) -> RunnerPoolSettings | None:
    """
    Pick the pool to prepare a chat's session on: the one its start would take now; None when it cannot prepare one.

    A `github` pool's job starts with its run, and a paused pool or one with no free slot would not take it now.
    """
    best = pick_past_cap(loads, needs).pool
    if best is None or pause_for(best, needs) is not None or runner_hold(best):
        return None
    pool = find_pool(start_pools(found), best.pool)
    return None if pool is None or pool.runner_workflow is not None else pool


def pick_start(
    found: FoundTask, loads: list[PoolLoad], needs: Needs, *, within_cap: bool, prepared: Prepared | None = None
) -> tuple[RunnerPoolSettings, str]:
    """
    Pick the start's pool, and say why the run cannot start in it now ("" when it can).

    `within_cap`: one with a free slot, else why none takes it. A run past the cap is refused only when no pool has the
    harnesses it `needs`. A `prepared` session's pool is kept while it has them, is connected and not paused: its
    workspace is there. With no pool to give, the first is returned.
    """
    pools = start_pools(found)
    at_hand = [p for p in loads if prepared and p.pool == prepared.pool and p.runners and fits(p, needs)]
    kept = [p for p in at_hand if pause_for(p, needs) is None]
    picked = pick(loads, needs=needs, kept=found.kept_pool) if within_cap else pick_past_cap(kept or loads, needs)
    if picked.pool is None:
        return pools[0], picked.detail
    return find_pool(pools, picked.pool.pool) or pools[0], ""
