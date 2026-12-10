"""
Each runner pool's pause (`pool_pauses`, `fact.core.pool_pause`): stored, moved later, cleared and read.

`set_pause` stores a pool's pause; a runner's (`only_later`) never moves `paused_until` earlier, so a stale sender (an
older worker generation, a runner whose window already reset) cannot reopen a pool another one paused. `clear` (a
person) removes it. `effective_pauses` gives, for each pool it is given (keyed `<project>/<pool>`, `fact.api.pools`),
the pause that holds it now: its own or that of a pool whose `blocks` names it, while its `paused_until` is in the
future. Times come from `utcnow`, which
tests replace to move the clock.
"""

from datetime import UTC, datetime

from fact.core.models import utcnow
from fact.core.pool_pause import PoolPause, effective
from fact.core.pools import RunnerPoolSettings
from fact.core.runner_models import PoolPause as PoolPauseRow
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession


def now() -> datetime:
    """Return the API's time for pauses (a test replaces `utcnow` here)."""
    return utcnow()


def _aware(at: datetime) -> datetime:
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def _model(row: PoolPauseRow) -> PoolPause:
    return PoolPause(
        pool=row.pool, paused_until=row.paused_until, reason=row.reason, set_by=row.set_by, set_at=row.set_at
    )


async def stored(session: AsyncSession) -> list[PoolPause]:
    """Every stored pause, ended or not."""
    return [_model(r) for r in await session.scalars(select(PoolPauseRow).order_by(PoolPauseRow.pool))]


async def effective_pauses(
    pools: list[RunnerPoolSettings], session: AsyncSession, at: datetime | None = None
) -> dict[str, PoolPause]:
    """Return the pause that holds each of the (keyed) `pools` now, by key; a pool nothing holds is not in it."""
    at, pauses = at or now(), await stored(session)
    found = {p.name: effective(p.name, pauses, pools, at) for p in pools}
    return {pool: pause for pool, pause in found.items() if pause is not None}


async def set_pause(  # noqa: PLR0913 - what a pause is made of
    session: AsyncSession, pool: str, until: datetime, reason: str, set_by: str, *, only_later: bool
) -> tuple[PoolPause, bool]:
    """Store the pool's pause; with `only_later` keep a stored one that ends at or after `until`. Return it, and if set."""
    until, at = _aware(until), now()
    row = await session.get(PoolPauseRow, pool, populate_existing=True)
    if row is not None and only_later and _aware(row.paused_until) >= until:
        return _model(row), False
    if row is None:
        row = PoolPauseRow(pool=pool)
        session.add(row)
    row.paused_until, row.reason, row.set_by, row.set_at = until, reason, set_by, at
    try:
        await session.commit()
    except IntegrityError:  # another sender stored the pool's first pause meanwhile: decide against it
        await session.rollback()
        return await set_pause(session, pool, until, reason, set_by, only_later=only_later)
    return _model(row), True


async def clear(session: AsyncSession, pool: str) -> bool:
    """Remove the pool's pause; return whether there was one."""
    row = await session.get(PoolPauseRow, pool)
    if row is None:
        return False
    await session.delete(row)
    await session.commit()
    return True
