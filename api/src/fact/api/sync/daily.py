"""
The task sync's work that is about no project, once a day on its own: the old webhook deliveries pruned.

When it last ran is a row of `sync_leases`, taken in one `UPDATE ... WHERE` a day went by, so of two instances of the
service one does it, and a restart does not do it again.
"""

from datetime import datetime, timedelta

from fact.api.webhooks.deliveries import prune_deliveries
from fact.core.logging import get_logger
from fact.core.task_mirror_models import SyncLease
from sqlalchemy import or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

log = get_logger(__name__)

DAILY = "daily"
EVERY = timedelta(days=1)


async def run_daily(sessions: async_sessionmaker[AsyncSession], now: datetime) -> timedelta:
    """Do the day's work if a day went by since it last ran; return how long until it is due again."""
    async with sessions() as session:
        row = await session.get(SyncLease, DAILY)
        if row is None:
            session.add(SyncLease(name=DAILY))
            try:
                await session.commit()
            except IntegrityError:  # the other instance's
                await session.rollback()
        elif row.started_at is not None and now - row.started_at < EVERY:
            return row.started_at + EVERY - now
        due = or_(SyncLease.started_at.is_(None), SyncLease.started_at <= now - EVERY)
        taken = await session.execute(
            update(SyncLease)
            .where(SyncLease.name == DAILY, due)
            .values(started_at=now)
            .execution_options(synchronize_session=False)
        )
        if taken.rowcount:  # type: ignore[attr-defined] - one transaction: a failure leaves the day's work due
            log.info("task_sync_daily_done", pruned_deliveries=await prune_deliveries(session, now))
        await session.commit()
    return EVERY
