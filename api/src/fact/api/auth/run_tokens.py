"""
Run tokens (`docs/spec/09-runners-and-harnesses.md`, GitHub runners: Credentials): a session credential for one run.

A GitHub runners job gets one in exchange for its OIDC token (`fact.api.routers.github_jobs`). It is a `runner`
credential limited to that run (`Caller.run_id`): only the routes whose policy is `runner(run=True)` take it (the
run's push tokens and artifact URLs), each for that run alone (`fact.api.auth.scope`), while the run is active and
until `LIFETIME` passed. Random, shown once and stored only as its SHA-256 (`run_tokens`). Never log one.
"""

import secrets
from datetime import UTC, datetime, timedelta

from fact.api.auth.pool_tokens import aware, token_hash
from fact.core.enums import RunStatus
from fact.core.models import Run
from fact.core.runner_models import RunToken
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

PREFIX = "fact_run_"  # tells a run token apart from other Bearer tokens, and in a leaked secret scan
TOKEN_BYTES = 32
LIFETIME = timedelta(hours=6)  # GitHub's job limit: the job never outlives it


async def create(session: AsyncSession, run_id: str, now: datetime | None = None) -> tuple[str, datetime]:
    """Return a new token of the run and when it expires."""
    now = now or datetime.now(UTC)
    token = PREFIX + secrets.token_urlsafe(TOKEN_BYTES)
    expires = now + LIFETIME
    session.add(RunToken(run_id=run_id, token_hash=token_hash(token), created_at=now, expires_at=expires))
    await session.commit()
    return token, expires


async def run_of(sessions: async_sessionmaker[AsyncSession], token: str, now: datetime | None = None) -> str | None:
    """Return the run of a valid token; None for a token unknown or expired, or whose run has ended."""
    now = now or datetime.now(UTC)
    async with sessions() as session:
        found = await session.execute(
            select(RunToken.expires_at, Run.id, Run.status)
            .join(Run, Run.id == RunToken.run_id)
            .where(RunToken.token_hash == token_hash(token))
        )
        row = found.first()
    if row is None or row.status == RunStatus.FINISHED or (aware(row.expires_at) or now) <= now:
        return None
    return row.id
