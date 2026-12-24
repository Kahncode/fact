"""A pool token just looked up is not looked up again for a while: a runner sends its tokens with every request."""

from datetime import UTC, datetime, timedelta

from fact.api.auth import pool_tokens
from fastapi import FastAPI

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
    assert await pool_tokens.use(sessions, created.token, "machine-1", now=soon, seen=seen) is not None
    assert await pool_tokens.use(sessions, created.token, "machine-2", now=soon, seen=seen) is None  # its own lookup
    assert await pool_tokens.use(sessions, created.token, "machine-1", now=later, seen=seen) is None
