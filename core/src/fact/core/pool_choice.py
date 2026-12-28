"""
Which of its project's pools takes a run: by priority, strictly (`docs/spec/runner-pools.md`, A project's pools have priorities).

A slot goes to the highest priority pool that can take the run: not paused, under its own `max_concurrent_runs` if it has one, and
with a free slot its connected runners advertise. A lower pool gets work only while no higher one can. Pools of equal
priority are one tier: the one with the fewest runs holding a slot, then the one given a run the longest ago.

A pool is chosen at every grant, a run's start and each slot it asks back after a long wait, and never in between: a
run holding a workspace stays on its pool. A run kept to one pool (`runs.kept_pool`: a comparison's, Run on a task's) is
offered that one alone, and waits while it takes none. A run past the cap (a person's start, a chat) takes the highest connected
pool that is not paused, whatever its cap and free slots (`pick_past_cap`).

It is pure, over the pools' loads: `start_next` (`fact.api.scheduler`), a start (`fact.api.start_pools`) and the
scheduler's preview (`fact.core.start_queue`) all pick through it.
"""

from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime, timedelta

from fact.core.capacity import capacity_hold
from fact.core.pool_pause import PoolPause
from fact.core.pools import GITHUB_POOL
from fact.core.scheduler import Hold, PoolLoad, SlotRequest
from pydantic import BaseModel, ConfigDict

NEVER = datetime(1, 1, 1, tzinfo=UTC)  # before every grant: a pool never given a run comes first
NO_POOL = "its project has no runner pool the factory could read"


class PoolPick(BaseModel):
    """The pool that takes a run, or why none of its project's does."""

    model_config = ConfigDict(frozen=True)

    pool: PoolLoad | None = None
    hold: Hold | None = None  # with no pool: POOL_PAUSED, CAP or RUNNERS
    detail: str = ""  # each pool's reason, in priority order


def in_order(pools: Iterable[PoolLoad]) -> list[PoolLoad]:
    """Return a project's `pools` in the order they are offered its next run."""
    return sorted(pools, key=lambda p: (-p.priority, p.slots, p.granted_at or NEVER, p.pool))


def _always(_: PoolPause) -> bool:
    return True


def refusal(pool: PoolLoad, held_by: Callable[[PoolPause], bool] = _always) -> tuple[Hold, str] | None:
    """Why `pool` takes no run now: its pause (when `held_by` says it holds the run), its cap, its runners; None: it does."""
    if pool.pause is not None and held_by(pool.pause):
        return Hold.POOL_PAUSED, pool.pause.detail()
    if pool.max_concurrent_runs is not None and pool.slots >= pool.max_concurrent_runs:
        return Hold.CAP, f"runner pool {pool.pool} max_concurrent_runs {pool.max_concurrent_runs} reached"
    if busy := runner_hold(pool):
        return Hold.RUNNERS, busy
    return None


def runner_hold(pool: PoolLoad) -> str:
    """Why the pool's runners take no new run; "" when they do. A `github` pool's runs dispatch a job each: its `hold`."""
    return pool.hold if pool.pool_type == GITHUB_POOL else capacity_hold(pool.pool, pool.runners)


def pick(pools: Iterable[PoolLoad], held_by: Callable[[PoolPause], bool] = _always) -> PoolPick:
    """Return the first of a project's `pools`, in order, that takes a run within its cap and its runners' free slots."""
    refused: list[tuple[Hold, str]] = []
    for pool in in_order(pools):
        if (why := refusal(pool, held_by)) is None:
            return PoolPick(pool=pool)
        refused.append(why)
    if not refused:
        return PoolPick(hold=Hold.RUNNERS, detail=NO_POOL)
    holds = {hold for hold, _ in refused}
    # paused only when every pool is: else the others' cap or runners are what a person can act on
    hold = next((h for h in (Hold.CAP, Hold.RUNNERS) if h in holds), Hold.POOL_PAUSED)
    return PoolPick(hold=hold, detail="; ".join(detail for _, detail in refused))


def usable(pools: Sequence[PoolLoad], *, built_in: bool, kept: str | None = None) -> list[PoolLoad]:
    """
    Return the pools a run may use: the one it is `kept` to, if any.

    A built-in workflow's never uses a `github` one, whose job loads the project's alone.
    """
    return [p for p in pools if kept in {None, p.pool} and not (built_in and p.pool_type == GITHUB_POOL)]


def undeclared_pool(key: str) -> str:
    """Say that the pool a run is kept to is gone from its project."""
    return f"the run keeps to runner pool {key}, which its project no longer declares"


def pick_for(request: SlotRequest, pools: Sequence[PoolLoad]) -> PoolPick:
    """
    Return the pool that takes the run asking for a slot back, never a `github` one for a built-in workflow's.

    A run a pause does not hold (`SlotRequest.held_by`) still takes a pool that is not paused first, and a paused one
    only when no other has a runner connected.
    """
    pools = usable(pools, built_in=request.built_in, kept=request.kept_pool)
    if request.kept_pool is not None and not pools:
        return PoolPick(hold=Hold.RUNNERS, detail=undeclared_pool(request.kept_pool))
    picked = pick(pools)
    if picked.pool is not None or any(p.pause is None and serves(p) for p in pools):
        return picked
    return pick(pools, request.held_by)


def serves(pool: PoolLoad) -> bool:
    """Whether a runner serves the pool: one connected, or a `github` pool whose runs have a runner for their workflows."""
    return not pool.hold if pool.pool_type == GITHUB_POOL else bool(pool.runners)


def pick_past_cap(pools: Iterable[PoolLoad]) -> PoolLoad | None:
    """
    Return the pool of a run that ignores the cap and the free slots; None without any pool.

    The highest priority one with a runner connected that is not paused, else the highest with one, else the highest.
    """
    ranked = in_order(pools)
    unpaused = [p for p in ranked if serves(p) and p.pause is None]
    return next(iter([*unpaused, *(p for p in ranked if serves(p)), *ranked]), None)


def given(pools: Sequence[PoolLoad], key: str) -> list[PoolLoad]:
    """Return `pools` once the pool of `key` is given one more run: a slot held, a free one less, the latest grant."""
    latest = max((p.granted_at or NEVER for p in pools), default=NEVER) + timedelta(microseconds=1)
    return [_given(p, latest) if p.pool == key else p for p in pools]


def _given(pool: PoolLoad, at: datetime) -> PoolLoad:
    runners = list(pool.runners)
    index = next((i for i, r in enumerate(runners) if r.free > 0), None)
    if index is not None:
        runners[index] = runners[index].model_copy(update={"free": runners[index].free - 1})
    return pool.model_copy(update={"slots": pool.slots + 1, "granted_at": at, "runners": runners})
