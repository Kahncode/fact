"""
Each runner pool's pause (`pool_pauses`, `fact.core.pool_pause`): stored, moved later, cleared and read.

`set_pause` stores a pool's pause; a runner's (`only_later`) never moves `paused_until` earlier, so a stale sender (an
older worker generation, a runner whose window already reset) cannot reopen a pool another one paused, and never
shortens a person's pause, which has no end (`until` None: stored as `no_end`, `paused_until` at `NO_END`). `clear` (a
person) removes it. A pause set over one that has not ended keeps its `since`: the pool has been paused since then
(`PoolPause.holds`). `pause_misconfigured` is fact's own, for a runner configuration error a step raised, or an error of a
workflow's code: it has no end either, replaces any other, as its reason says what to fix, and holds every run started before it, the one that raised
it included. `effective_pauses` gives, for each pool it is given (keyed `<project>/<pool>`, `fact.api.pools`),
the pause that holds it now: its own, while its `paused_until` is in the future. `ended_since` gives the pools whose
pause reached its end since a time, for the runners' heartbeats to start their work again. Times come from `utcnow`, which
tests replace to move the clock.
"""

from collections.abc import Collection, Iterable, Mapping
from datetime import datetime
from typing import Any

from fact.api import audit
from fact.core.db import roll_back
from fact.core.harness_pauses import HarnessPause
from fact.core.model_columns import as_utc, utcnow
from fact.core.models import Run
from fact.core.pool_pause import NO_END, SET_BY_FACT, PoolPause
from fact.core.pools import RunnerPoolSettings
from fact.core.runner_models import PoolPause as PoolPauseRow
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession


def now() -> datetime:
    """Return the API's time for pauses (a test replaces `utcnow` here)."""
    return utcnow()


def _model(row: PoolPauseRow) -> PoolPause:
    until = None if row.no_end else row.paused_until
    return PoolPause(
        pool=row.pool,
        paused_until=until,
        reason=row.reason,
        set_by=row.set_by,
        set_at=row.set_at,
        since=row.since,
        file=row.file,
        line=row.line,
        home_sha=row.home_sha,
    )


async def stored(session: AsyncSession, pools: Collection[str] | None = None) -> list[PoolPause]:
    """Every stored pause, or those of `pools` (keyed), ended or not."""
    query = select(PoolPauseRow).order_by(PoolPauseRow.pool)
    if pools is not None:
        query = query.where(PoolPauseRow.pool.in_(sorted(pools)))
    return [_model(r) for r in await session.scalars(query)]


async def effective_pauses(
    pools: list[RunnerPoolSettings], session: AsyncSession, at: datetime | None = None
) -> dict[str, PoolPause]:
    """Return the pause that holds each of the (keyed) `pools` now, by key; a pool nothing holds is not in it."""
    at, keys = at or now(), {p.name for p in pools}
    return {p.pool: p for p in await stored(session) if p.pool in keys and p.active(at)}


def ended_since(pauses: Iterable[PoolPause | HarnessPause], since: Mapping[str, datetime], at: datetime) -> list[str]:
    """Return the pools of `since` whose pause, or a harness's, of `pauses`, reached its end after the pool's time there, and by `at`."""
    return [p.pool for p in pauses if p.paused_until and p.pool in since and since[p.pool] < p.paused_until <= at]


async def set_pause(  # noqa: PLR0913 - what a pause is made of
    session: AsyncSession,
    pool: str,
    until: datetime | None,
    reason: str,
    set_by: str,
    *,
    only_later: bool,
    anew: bool = False,
) -> tuple[PoolPause, bool]:
    """
    Store the pool's pause, `until` None for one without end; return it, and whether it was set.

    With `only_later`, keep a stored one that ends at or after `until` (one without end always does). `anew`: the pool
    counts as paused from now, though it was already.
    """
    try:
        pause, changed = await _put(session, pool, until, reason, set_by, only_later=only_later, anew=anew)
        await session.commit()
    except IntegrityError:  # another sender stored the pool's first pause meanwhile: decide against it
        await session.rollback()
        return await set_pause(session, pool, until, reason, set_by, only_later=only_later, anew=anew)
    return pause, changed


async def _put(  # noqa: PLR0913 - what a pause is made of
    session: AsyncSession,
    pool: str,
    until: datetime | None,
    reason: str,
    set_by: str,
    *,
    only_later: bool,
    anew: bool,
    where: tuple[str | None, int | None, str | None] = (None, None, None),
) -> tuple[PoolPause, bool]:
    """Do what `set_pause` says in the caller's transaction, which it commits."""
    ends, at = NO_END if until is None else as_utc(until), now()
    row = await session.get(PoolPauseRow, pool, populate_existing=True)
    if row is not None and only_later and (row.no_end or row.paused_until >= ends):
        return _model(row), False
    if row is None:
        row = PoolPauseRow(pool=pool)
        session.add(row)
    going = not anew and row.paused_until is not None and (row.no_end or row.paused_until > at)
    row.since = (row.since or row.set_at) if going else at  # one pause follows another: paused since then
    row.paused_until, row.no_end, row.reason, row.set_by, row.set_at = ends, until is None, reason, set_by, at
    row.file, row.line, row.home_sha = where
    return _model(row), True


async def pause_misconfigured(  # noqa: PLR0913 - what a pause is made of
    session: AsyncSession,
    pool: str,
    reason: str,
    run: Run,
    detail: dict[str, Any],
    *,
    where: tuple[str | None, int | None, str | None] = (None, None, None),
) -> tuple[PoolPause, bool]:
    """
    Pause the pool until a person resumes it; return the pause, and whether it says more.

    It is for a runner configuration error, or for a workflow code error raised at `where` (its file,
    line, and the home commit holding that file, None when the home does not).

    False when it was paused for this very reason already, as by another run on the same machine. One that says more is
    in the pool's audit log with `detail`, as what a step of `run` raised, in the same transaction as the pause.
    """
    row = await session.get(PoolPauseRow, pool)
    told = row is not None and row.no_end and row.set_by == SET_BY_FACT and row.reason == reason
    try:
        pause, _ = await _put(session, pool, None, reason, SET_BY_FACT, only_later=False, anew=True, where=where)
        if not told:
            audit.record_pool(session, pool, "pool.pause", run, detail)
        await session.commit()
    except IntegrityError:  # as in `set_pause`
        await roll_back(session, run)
        return await pause_misconfigured(session, pool, reason, run, detail, where=where)
    return pause, not told


async def clear(session: AsyncSession, pool: str) -> bool:
    """Remove the pool's pause; return whether there was one."""
    row = await session.get(PoolPauseRow, pool)
    if row is None:
        return False
    await session.delete(row)
    await session.commit()
    return True
