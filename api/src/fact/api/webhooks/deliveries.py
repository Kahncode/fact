"""
The deliveries received (`webhook_deliveries`): forgotten when handling one failed, and pruned once old.

A delivery's id is stored before it is handled, so a repeated one does nothing. When handling it fails, its row is
deleted, so GitHub's redelivery (the same id) is handled again. Duplicate detection only needs a recent window, since
GitHub redelivers within days: the task sync prunes the rows older than `DELIVERY_RETENTION`.
"""

from datetime import datetime, timedelta

from fact.core.db import changed_rows
from fact.core.webhook_models import WebhookDelivery
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

DELIVERY_RETENTION = timedelta(days=30)


async def forget_delivery(state: State, delivery: str) -> None:
    """Delete a delivery's row, so its redelivery is handled again."""
    async with state.sessions() as session:
        await session.execute(delete(WebhookDelivery).where(WebhookDelivery.id == delivery))
        await session.commit()


async def prune_deliveries(session: AsyncSession, now: datetime) -> int:
    """Delete the deliveries received before `DELIVERY_RETENTION`; return how many. The caller commits."""
    cutoff = now - DELIVERY_RETENTION
    return await changed_rows(session, delete(WebhookDelivery).where(WebhookDelivery.received_at < cutoff))
