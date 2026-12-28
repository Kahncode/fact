"""A pool token just looked up is not looked up again for a while: a runner sends its tokens with every request."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

from fact.api.auth import pool_tokens
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

T0 = datetime(2026, 1, 1, tzinfo=UTC)
POOL = "fact/docker"


async def test_a_token_is_looked_up_again_only_once_its_time_in_the_cache_is_over(app: FastAPI) -> None:
    sessions, seen = app.state.sessions, pool_tokens.SeenTokens()
    async with sessions() as session:
        created = await pool_tokens.create(session, POOL, "test")
    assert await pool_tokens.use(sessions, created.token, "machine-1", now=T0, seen=seen) is not None
    async with sessions() as session:
        await pool_tokens.revoke(session, POOL, created.row.id)  # behind the cache's back

    later = T0 + pool_tokens.SEEN_FOR
    soon = later - timedelta(seconds=1)

    async def revoked(machine: str, now: datetime) -> bool:
        used = await pool_tokens.use(sessions, created.token, machine, now=now, seen=seen)
        assert used is not None
        return used.revoked

    assert not await revoked("machine-1", soon)
    assert await revoked("machine-2", soon)  # its own lookup
    assert await revoked("machine-1", later)


async def test_a_token_dropped_while_it_is_looked_up_is_not_kept(app: FastAPI) -> None:
    """The lookup may have read the token before its revocation committed: kept, it would pass for a day."""
    sessions, seen = app.state.sessions, pool_tokens.SeenTokens()
    async with sessions() as session:
        created = await pool_tokens.create(session, POOL, "test")

    @asynccontextmanager
    async def revoked_meanwhile() -> AsyncIterator[AsyncSession]:
        async with sessions() as session:
            yield session
        async with sessions() as other:  # read by now, not kept yet
            await pool_tokens.revoke(other, POOL, created.row.id)
        seen.drop(created.row.id)

    await pool_tokens.use(revoked_meanwhile, created.token, "machine-1", now=T0, seen=seen)  # ty: ignore[invalid-argument-type] - a stand-in for the session factory

    again = await pool_tokens.use(sessions, created.token, "machine-1", now=T0, seen=seen)
    assert again is not None
    assert again.revoked
