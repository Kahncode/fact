"""
Pool tokens (`docs/spec/access.md`, Auth): the long-lived key a runner joins its pool with, a `runner` credential.

A token is random, shown once when it is created and stored only as its SHA-256 (`pool_tokens`). A token is one
runner (`docs/spec/connecting-a-runner.md`, Connecting a runner): its first heartbeat binds it to that machine (`bind`),
and a call with it from another machine id is refused from then on (`OtherMachineError`, 403). Revoking one refuses its
pool from then on (`Used.revoked`: its row stays, so the API can name the pool) and forgets its runner's heartbeat on it,
so the runner is listed no more and given no new run. Deleting a project revokes all of its pools' (`revoke_project`).
Each lookup sets its `last_used_at` (at most every `TOUCH_EVERY`), so it is as old as the last lookup, up to `SEEN_FOR`.

A runner sends its tokens with every request, so a valid one is kept for `SEEN_FOR` (`SeenTokens`, in this process's
memory: losing it costs one query) and not looked up again meanwhile. Revoking and binding through the API's routes drop
what they change, at once.
"""

import hashlib
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from fact.core.auth_models import PoolToken
from fact.core.pools import pool_key
from fact.core.runner_models import RunnerHeartbeat
from sqlalchemy import ColumnElement, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import InstrumentedAttribute

PREFIX = "fact_pool_"  # tells a pool token apart from other Bearer tokens, and in a leaked secret scan
TOKEN_BYTES = 32
TOUCH_EVERY = timedelta(seconds=30)
SEEN_FOR = timedelta(hours=24)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class OtherMachineError(Exception):
    """A token bound to one machine came from another: that machine connects with a token of its own."""

    def __init__(self, name: str, pool: str) -> None:
        super().__init__(
            f"pool token {name!r} of pool {pool} is bound to another machine: connect this machine to the pool with "
            "a token of its own (Connect a runner)"
        )


@dataclass(frozen=True)
class Used:
    """A token's record, as a call found it: a `revoked` one serves its pool no more."""

    id: int
    pool: str
    revoked: bool = False


@dataclass
class SeenTokens:
    """The valid tokens looked up lately, by token hash and the machine that sent them."""

    _found: dict[tuple[str, str | None], tuple[datetime, Used]] = field(default_factory=dict)
    drops: int = 0  # a lookup going on while one was dropped may have read it before its change: not kept

    def get(self, hashed: str, machine_id: str | None, now: datetime) -> Used | None:
        found = self._found.get((hashed, machine_id))
        return found[1] if found is not None and now < found[0] else None

    def put(self, hashed: str, machine_id: str | None, used: Used, now: datetime) -> None:
        self._found = {key: kept for key, kept in self._found.items() if now < kept[0]}
        self._found[(hashed, machine_id)] = (now + SEEN_FOR, used)

    def drop(self, token_id: int, *, keep_machine: str | None = None) -> None:
        """Forget the token, except as sent by `keep_machine` (the one it is now bound to)."""
        self.drops += 1
        self._found = {
            key: kept
            for key, kept in self._found.items()
            if kept[1].id != token_id or (keep_machine is not None and key[1] == keep_machine)
        }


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


async def revoke_project(session: AsyncSession, project: str) -> list[int]:
    """
    Revoke every token of `project`'s pools and forget their heartbeats, in the caller's transaction; return their ids.

    Once it commits, the caller drops them from `SeenTokens`. The name is compared whole and as written: in a `LIKE`,
    its `_` would match any character.
    """
    owner = pool_key(project, "")

    def owned(pool: InstrumentedAttribute[str]) -> ColumnElement[bool]:
        return func.substr(pool, 1, len(owner)) == owner

    query = select(PoolToken.id).where(owned(PoolToken.pool), PoolToken.revoked_at.is_(None))
    ids = list(await session.scalars(query))
    for statement in (
        update(PoolToken).where(PoolToken.id.in_(ids)).values(revoked_at=datetime.now(UTC)),
        delete(RunnerHeartbeat).where(owned(RunnerHeartbeat.pool)),
    ):
        await session.execute(statement.execution_options(synchronize_session=False))
    return ids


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
    sessions: async_sessionmaker[AsyncSession],
    token: str,
    machine_id: str | None = None,
    now: datetime | None = None,
    seen: SeenTokens | None = None,
) -> Used | None:
    """
    Return the token's record, marking a valid one used; None for a token unknown.

    Raise `OtherMachineError` when it is bound to a machine other than `machine_id`, revoked or not. `last_used_at` moves at most once
    per `TOUCH_EVERY`: a runner calls the API many times a second while it streams a step's log, and the Settings page
    shows the time to the minute.
    """
    now = now or datetime.now(UTC)
    hashed = token_hash(token)
    if seen is not None and (cached := seen.get(hashed, machine_id, now)) is not None:
        return cached
    drops = seen.drops if seen is not None else 0
    async with sessions() as session:
        row = await session.scalar(select(PoolToken).where(PoolToken.token_hash == hashed))
        if row is None:
            return None
        if row.machine_id is not None and machine_id is not None and row.machine_id != machine_id:
            raise OtherMachineError(row.name, row.pool)
        if row.revoked_at is not None:
            return Used(row.id, row.pool, revoked=True)
        used = row.last_used_at
        if used is None or now - used >= TOUCH_EVERY:
            row.last_used_at = now
            await session.commit()
        found = Used(row.id, row.pool)
    if seen is not None and seen.drops == drops:
        seen.put(hashed, machine_id, found, now)
    return found
