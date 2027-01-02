"""
Each runner pool's paused harnesses (`harness_pauses`, `fact.core.harness_pauses`): stored, moved later, cleared, read.

It follows a pool's pause (`fact.api.pool_pauses`, whose clock it reads): a runner only moves a pause's end later, so a
stale sender cannot reopen a harness, and one that follows another before its end keeps its `since`. Only a person
clears one before its end.
"""

from collections.abc import Collection
from datetime import datetime

from fact.api.pool_pauses import now
from fact.core.harness_pauses import HarnessPause
from fact.core.model_columns import as_utc
from fact.core.runner_models import HarnessPause as HarnessPauseRow
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession


def _model(row: HarnessPauseRow) -> HarnessPause:
    return HarnessPause(
        pool=row.pool,
        harness=row.harness,
        label=row.label,
        paused_until=row.paused_until,
        reason=row.reason,
        set_by=row.set_by,
        set_at=row.set_at,
        since=row.since,
    )


async def stored(session: AsyncSession, pools: Collection[str], *, after: datetime | None = None) -> list[HarnessPause]:
    """Return the pauses of the harnesses of `pools` (keyed), ended or not; with `after`, those ending later alone."""
    query = select(HarnessPauseRow).where(HarnessPauseRow.pool.in_(sorted(pools)))
    if after is not None:
        query = query.where(HarnessPauseRow.paused_until > after)
    rows = await session.scalars(query.order_by(HarnessPauseRow.pool, HarnessPauseRow.harness))
    return [_model(row) for row in rows]


async def effective(session: AsyncSession, pools: Collection[str]) -> list[HarnessPause]:
    """Return the harnesses of `pools` (keyed) paused now."""
    return await stored(session, pools, after=now())


async def pause_harness(  # noqa: PLR0913, PLR0917 - what a pause is made of
    session: AsyncSession, pool: str, harness: str, label: str, until: datetime, reason: str, set_by: str
) -> tuple[HarnessPause, bool]:
    """Pause the pool's harness of this key until `until`, unless it is paused until then already; return both facts."""
    ends, at = as_utc(until), now()
    row = await session.get(HarnessPauseRow, (pool, harness), populate_existing=True)
    if row is not None and row.paused_until >= ends:
        return _model(row), False
    if row is None:
        row = HarnessPauseRow(pool=pool, harness=harness, since=at)
        session.add(row)
    elif row.paused_until <= at:  # the last one had ended: paused since now
        row.since = at
    row.label, row.paused_until, row.reason, row.set_by, row.set_at = label, ends, reason, set_by, at
    try:
        await session.commit()
    except IntegrityError:  # another runner stored its first pause meanwhile: decide against it
        await session.rollback()
        return await pause_harness(session, pool, harness, label, until, reason, set_by)
    return _model(row), True


async def clear(session: AsyncSession, pool: str, harness: str) -> HarnessPause | None:
    """Remove the harness's pause, which the caller commits; return it, or None when there was none."""
    row = await session.get(HarnessPauseRow, (pool, harness))
    if row is None:
        return None
    await session.delete(row)
    return _model(row)
