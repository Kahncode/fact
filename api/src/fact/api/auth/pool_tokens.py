"""
Pool tokens (`docs/spec/19-cloud.md`, Auth): the long-lived key a runner joins its pool with, a `runner` credential.

A token is random, shown once when it is created and stored only as its SHA-256 (`pool_tokens`). Several per pool,
for rotation; revoking one refuses it from then on, for every runner using it. Each use sets its `last_used_at` (at most every `TOUCH_EVERY`).
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fact.core.auth_models import PoolToken
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

PREFIX = "fact_pool_"  # tells a pool token apart from other Bearer tokens, and in a leaked secret scan
TOKEN_BYTES = 32
TOUCH_EVERY = timedelta(seconds=30)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def aware(moment: datetime | None) -> datetime | None:
    """SQLite drops the zone: every moment stored here is UTC."""
    return moment.replace(tzinfo=UTC) if moment is not None and moment.tzinfo is None else moment


@dataclass(frozen=True)
class Created:
    row: PoolToken
    token: str  # the only time it is known


async def create(session: AsyncSession, pool: str, name: str, now: datetime | None = None) -> Created:
    token = PREFIX + secrets.token_urlsafe(TOKEN_BYTES)
    row = PoolToken(pool=pool, name=name, token_hash=token_hash(token), created_at=now or datetime.now(UTC))
    session.add(row)
    await session.commit()
    return Created(row, token)


async def active(session: AsyncSession) -> list[PoolToken]:
    """Every token not revoked, oldest first."""
    query = select(PoolToken).where(PoolToken.revoked_at.is_(None)).order_by(PoolToken.created_at, PoolToken.id)
    return list(await session.scalars(query))


async def revoke(session: AsyncSession, pool: str, token_id: int, now: datetime | None = None) -> bool:
    """Revoke the pool's token; False when it has no such token not revoked yet."""
    revoked = await session.execute(
        update(PoolToken)
        .where(PoolToken.id == token_id, PoolToken.pool == pool, PoolToken.revoked_at.is_(None))
        .values(revoked_at=now or datetime.now(UTC))
    )
    await session.commit()
    return revoked.rowcount == 1  # type: ignore[attr-defined]


async def pool_of(sessions: async_sessionmaker[AsyncSession], token: str, now: datetime | None = None) -> str | None:
    """
    Return the pool of a valid token, marking it used; None for a token unknown or revoked.

    `last_used_at` moves at most once per `TOUCH_EVERY`: a runner calls the API many times a second while it streams
    a step's log, and the Settings page shows the time to the minute.
    """
    now = now or datetime.now(UTC)
    async with sessions() as session:
        row = await session.scalar(select(PoolToken).where(PoolToken.token_hash == token_hash(token)))
        if row is None or row.revoked_at is not None:
            return None
        used = aware(row.last_used_at)
        if used is None or now - used >= TOUCH_EVERY:
            row.last_used_at = now
            await session.commit()
        return row.pool
