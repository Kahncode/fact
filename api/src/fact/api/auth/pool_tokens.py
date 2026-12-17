"""
Pool tokens (`docs/spec/access.md`, Auth): the long-lived key a runner joins its pool with, a `runner` credential.

A token is random, shown once when it is created and stored only as its SHA-256 (`pool_tokens`). A token is one
runner (`docs/spec/connecting-a-runner.md`, Connecting a runner): its first heartbeat binds it to that machine (`bind`),
and a call with it from another machine id is refused from then on (`OtherMachineError`, 403). Revoking one refuses it
from then on and forgets its runner's heartbeat on its pool, so the runner is listed no more and given no new run.
Each use sets its `last_used_at` (at most every `TOUCH_EVERY`).
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fact.core.auth_models import PoolToken
from fact.core.runner_models import RunnerHeartbeat
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

PREFIX = "fact_pool_"  # tells a pool token apart from other Bearer tokens, and in a leaked secret scan
TOKEN_BYTES = 32
TOUCH_EVERY = timedelta(seconds=30)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def aware(moment: datetime | None) -> datetime | None:
    """SQLite drops the zone: every moment stored here is UTC."""
    return moment.replace(tzinfo=UTC) if moment is not None and moment.tzinfo is None else moment


class OtherMachineError(Exception):
    """A token bound to one machine came from another: that machine connects with a token of its own."""

    def __init__(self, name: str, pool: str) -> None:
        super().__init__(
            f"pool token {name!r} of pool {pool} is bound to another machine: connect this machine to the pool with "
            "a token of its own (Connect a runner)"
        )


@dataclass(frozen=True)
class Used:
    """A valid token's record, as a call found it."""

    id: int
    pool: str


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
    """Revoke the pool's token, and forget its runner's heartbeat; False when it has no such token not revoked yet."""
    row = await session.scalar(
        select(PoolToken).where(PoolToken.id == token_id, PoolToken.pool == pool, PoolToken.revoked_at.is_(None))
    )
    if row is None:
        return False
    row.revoked_at = now or datetime.now(UTC)
    if row.machine_id is not None:  # the runner it was: listed no more, given no new run
        await session.execute(
            delete(RunnerHeartbeat).where(RunnerHeartbeat.pool == pool, RunnerHeartbeat.machine_id == row.machine_id)
        )
    await session.commit()
    return True


async def rename(session: AsyncSession, pool: str, token_id: int, name: str) -> PoolToken | None:
    """Name the pool's token, used or not; None when it has no such token not revoked. The token itself stays."""
    row = await session.scalar(
        select(PoolToken).where(PoolToken.id == token_id, PoolToken.pool == pool, PoolToken.revoked_at.is_(None))
    )
    if row is not None:
        row.name = name
        await session.commit()
    return row


async def bind(session: AsyncSession, token_ids: list[int], machine_id: str) -> list[PoolToken]:
    """
    Bind each of the tokens not bound yet to `machine_id` (a heartbeat's); return those bound to another machine.

    The update only takes a token still unbound, so two machines' first heartbeats racing on one token bind it once.
    """
    if not token_ids:
        return []
    await session.execute(
        update(PoolToken)
        .where(PoolToken.id.in_(token_ids), PoolToken.machine_id.is_(None))
        .values(machine_id=machine_id)
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    rows = await session.scalars(select(PoolToken).where(PoolToken.id.in_(token_ids)))
    return [r for r in rows if r.machine_id != machine_id]


async def use(
    sessions: async_sessionmaker[AsyncSession], token: str, machine_id: str | None = None, now: datetime | None = None
) -> Used | None:
    """
    Return a valid token's record, marking it used; None for a token unknown or revoked.

    Raise `OtherMachineError` when it is bound to a machine other than `machine_id`. `last_used_at` moves at most once
    per `TOUCH_EVERY`: a runner calls the API many times a second while it streams a step's log, and the Settings page
    shows the time to the minute.
    """
    now = now or datetime.now(UTC)
    async with sessions() as session:
        row = await session.scalar(select(PoolToken).where(PoolToken.token_hash == token_hash(token)))
        if row is None or row.revoked_at is not None:
            return None
        if row.machine_id is not None and machine_id is not None and row.machine_id != machine_id:
            raise OtherMachineError(row.name, row.pool)
        used = aware(row.last_used_at)
        if used is None or now - used >= TOUCH_EVERY:
            row.last_used_at = now
            await session.commit()
        return Used(row.id, row.pool)
