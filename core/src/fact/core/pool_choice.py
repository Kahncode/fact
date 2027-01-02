"""
Which of its project's pools takes a run: by priority, strictly (`docs/spec/runner-pools.md`, A project's pools have priorities).

A slot goes to the highest priority pool that can take the run: with the harnesses it needs (`fact.core.harness_needs`),
not paused for it (`pause_for`), under its own `max_concurrent_runs` if it has one, and
with a free slot its connected runners advertise. A lower pool gets work only while no higher one can. Pools of equal
priority are one tier: the one with the fewest runs holding a slot, then the one given a run the longest ago.

A pool is chosen at every grant, a run's start and each slot it asks back after a long wait, and never in between: a
run holding a workspace stays on its pool. A run kept to one pool (`runs.kept_pool`: a comparison's, Run on a task's) is
offered that one alone, and waits while it takes none. A run past the cap (a person's start, a chat) takes the highest
connected pool with its harnesses that is not paused, whatever its cap and free slots (`pick_past_cap`). When no pool
has them, the run waits, and the reason names the missing one.

A pool is paused for a run by its own pause, or when one of the run's sessions has every harness the pool has for it
paused (`pause_for`, `fact.core.harness_pauses`).

It is pure, over the pools' loads: `start_next` (`fact.api.scheduler`), a start (`fact.api.start_pools`) and the
scheduler's preview (`fact.core.start_queue`) all pick through it.
"""

from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime, timedelta
from typing import NamedTuple

from fact.core.capacity import capacity_hold
from fact.core.harness_needs import HarnessOption, Needs, SessionNeed
from fact.core.harness_pauses import HarnessesPaused
from fact.core.pool_pause import PoolPause
from fact.core.pools import GITHUB_POOL
from fact.core.scheduler import Hold, PoolLoad, SlotRequest
from pydantic import BaseModel, ConfigDict

NEVER = datetime(1, 1, 1, tzinfo=UTC)  # before every grant: a pool never given a run comes first
NO_POOL = "the project has no runner pool the factory could read"


class PoolPick(BaseModel):
    """The pool that takes a run, or why none of its project's does."""

    model_config = ConfigDict(frozen=True)

    pool: PoolLoad | None = None
    hold: Hold | None = None  # with no pool: HARNESS, POOL_PAUSED, CAP or RUNNERS
    detail: str = ""  # each pool's reason, in priority order


def in_order(pools: Iterable[PoolLoad]) -> list[PoolLoad]:
    """Return a project's `pools` in the order they are offered its next run."""
    return sorted(pools, key=lambda p: (-p.priority, p.slots, p.granted_at or NEVER, p.pool))


def pool_has(pool: PoolLoad, need: SessionNeed) -> bool:
    """
    Whether the pool has one harness the session can use: one that every machine connected to it can sign in to.

    A `github` pool, which has no machine to ask, has any, and so does one with no machine connected: that none is
    connected is then what a person reads.
    """
    return any(_has(pool, option) for option in need)


def _has(pool: PoolLoad, option: HarnessOption) -> bool:
    return pool.pool_type == GITHUB_POOL or all(option.had_by(r) for r in pool.runners)


def fits(pool: PoolLoad, needs: Needs) -> bool:
    """Whether the pool has one harness for each session."""
    return all(pool_has(pool, need) for need in needs)


def pause_for(pool: PoolLoad, needs: Needs = (), *, kept: bool = False) -> PoolPause | None:
    """
    Return what pauses `pool` for a run: its own pause, else its paused harnesses; None when it can take the run.

    The harnesses do when one of the run's sessions has every one the pool has for it paused, until the earliest time
    that gives each session one. A run `kept` to the pool never falls back: each of its sessions waits for the first of
    its list that the pool has. Whom the pause spares is `PoolPause.holds`'s, whichever it is.
    """
    if pool.pause is not None or not pool.harness_pauses:
        return pool.pause
    paused = {pause.harness: pause for pause in pool.harness_pauses}
    held = []
    for need in needs:
        usable_keys = [option.key for option in need if _has(pool, option)]
        keys = usable_keys[:1] if kept else usable_keys
        if keys and all(key in paused for key in keys):
            held.append([paused[key] for key in keys])
    return HarnessesPaused.of(held) if held else None


def _always(_: PoolPause) -> bool:
    return True


class Pauses(NamedTuple):
    """What pauses the pools a run may take, those with its harnesses."""

    pauses: list[PoolPause]  # of each pool whose pause holds the run
    can_give: bool  # one that no pause holds it from has a runner, so can give it a slot, now or once one is free


def pauses_of(
    pools: Iterable[PoolLoad], needs: Needs, held_by: Callable[[PoolPause], bool] = _always, *, kept: bool = False
) -> Pauses:
    """Return what pauses `pools` for a run of these `needs`, and whether one can still give it a slot."""
    found = [
        (pool, pause if (pause := pause_for(pool, needs, kept=kept)) is not None and held_by(pause) else None)
        for pool in pools
        if fits(pool, needs)
    ]
    return Pauses(
        [pause for _, pause in found if pause is not None],
        any(pause is None and serves(pool) for pool, pause in found),
    )


def missing_text(pools: Sequence[PoolLoad], needs: Needs, kept: str | None = None) -> str:
    """
    Say which harness no pool has, of pools none of which `fits`: "No runner pool has Claude Code".

    Of a run `kept` to one pool, that this one lacks it: another may have it.
    """
    lacked = [need for need in needs if not any(pool_has(pool, need) for pool in pools)]
    both = "" if lacked else "both "  # each is in some pool, but none has them all
    named = [" or ".join(dict.fromkeys(str(option) for option in need)) for need in lacked or needs]
    harnesses = f"{both}{' and '.join(dict.fromkeys(named))}"
    if kept is not None:
        return f"the run keeps to runner pool {kept}, which does not have {harnesses}"
    return f"No runner pool has {harnesses}"


def refusal(
    pool: PoolLoad, held_by: Callable[[PoolPause], bool] = _always, *, needs: Needs = (), kept: bool = False
) -> tuple[Hold, str] | None:
    """
    Why `pool` takes no run of these `needs` now: what pauses it for the run (`pause_for`), its cap, its runners.

    None when it does. A pause counts when `held_by` says it holds the run.
    """
    if (pause := pause_for(pool, needs, kept=kept)) is not None and held_by(pause):
        return Hold.POOL_PAUSED, pause.detail()
    if pool.max_concurrent_runs is not None and pool.slots >= pool.max_concurrent_runs:
        return Hold.CAP, f"runner pool {pool.pool} max_concurrent_runs {pool.max_concurrent_runs} reached"
    if busy := runner_hold(pool):
        return Hold.RUNNERS, busy
    return None


def runner_hold(pool: PoolLoad) -> str:
    """Why the pool's runners take no new run; "" when they do. A `github` pool's runs dispatch a job each: its `hold`."""
    return pool.hold if pool.pool_type == GITHUB_POOL else capacity_hold(pool.pool, pool.runners)


def pick(
    pools: Sequence[PoolLoad],
    held_by: Callable[[PoolPause], bool] = _always,
    *,
    needs: Needs = (),
    kept: str | None = None,
) -> PoolPick:
    """
    Return the first of a project's `pools`, in order, that takes a run within its cap and its runners' free slots.

    Only those with the harnesses it `needs` are considered; when none has them, that is why the run waits. `kept`: the one
    pool the run keeps to, which `pools` holds alone (`usable`), for that reason.
    """
    fitting = [p for p in pools if fits(p, needs)]
    if pools and not fitting:
        return PoolPick(hold=Hold.HARNESS, detail=missing_text(pools, needs, kept))
    refused: list[tuple[Hold, str]] = []
    for pool in in_order(fitting):
        if (why := refusal(pool, held_by, needs=needs, kept=kept is not None)) is None:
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
    return f"the run keeps to runner pool {key}, which the project no longer declares"


def pick_for(request: SlotRequest, pools: Sequence[PoolLoad]) -> PoolPick:
    """
    Return the pool that takes the run asking for a slot back, never a `github` one for a built-in workflow's.

    A run a pause does not hold (`SlotRequest.held_by`) still takes a pool that is not paused first, and a paused one
    only when no other with its harnesses has a runner connected.
    """
    pools, needs = usable(pools, built_in=request.built_in, kept=request.kept_pool), request.needs
    if request.kept_pool is not None and not pools:
        return PoolPick(hold=Hold.RUNNERS, detail=undeclared_pool(request.kept_pool))
    picked, kept = pick(pools, needs=needs, kept=request.kept_pool), request.kept_pool is not None
    if picked.pool is not None or any(
        serves(p) and fits(p, needs) and pause_for(p, needs, kept=kept) is None for p in pools
    ):
        return picked
    return pick(pools, request.held_by, needs=needs, kept=request.kept_pool)


def serves(pool: PoolLoad) -> bool:
    """Whether a runner serves the pool: one connected, or a `github` pool whose runs have a runner for their workflows."""
    return not pool.hold if pool.pool_type == GITHUB_POOL else bool(pool.runners)


def pick_past_cap(pools: Sequence[PoolLoad], needs: Needs = ()) -> PoolPick:
    """
    Return the pool of a run that ignores the cap and the free slots; none when no pool has the harnesses it `needs`.

    The highest priority one with a runner connected that is not paused, else the highest with one, else the highest.
    """
    ranked = in_order(p for p in pools if fits(p, needs))
    unpaused = [p for p in ranked if serves(p) and pause_for(p, needs) is None]
    if best := next(iter([*unpaused, *(p for p in ranked if serves(p)), *ranked]), None):
        return PoolPick(pool=best)
    return pick(pools, needs=needs)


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
