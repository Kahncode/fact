"""
Run tokens: a session credential for one run (`docs/spec/19-cloud.md`, A project's control activities use ...).

A GitHub runners job gets one in exchange for its OIDC token (`fact.api.routers.github_jobs`), and a project run's
control activities one from `POST /api/v1/runner/runs/{id}/run-token` (`fact.api.routers.runner_runs`). It is a
`runner` credential limited to that run (`Caller.run_id`): only the routes whose policy is `runner(run=True)` take it
(the run's records, outputs, messages, notifications, task reports, GitHub tokens and artifact URLs), each for that run
alone (`fact.api.auth.scope`), until `LIFETIME` passed and while the run is active or ended less than `ENDED_GRACE`
ago, so the bookkeeping after its end (the task report, the run-end notification, the cost comment) gets through.
Random, shown once and stored only as its SHA-256 (`run_tokens`). Never log one.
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
LIFETIME = timedelta(hours=6)  # GitHub's job limit: the job never outlives it; control activities ask again
ENDED_GRACE = timedelta(minutes=30)  # after the run ends: its end's bookkeeping, retries included


def live(status: str, ended_at: datetime | None, now: datetime) -> bool:
    """Tell whether a run with `status` that ended at `ended_at` still takes its credentials at `now`."""
    if status != RunStatus.FINISHED:
        return True
    ended = aware(ended_at)
    return ended is not None and now < ended + ENDED_GRACE


async def create(session: AsyncSession, run_id: str, now: datetime | None = None) -> tuple[str, datetime]:
    """Return a new token of the run and when it expires."""
    now = now or datetime.now(UTC)
    token = PREFIX + secrets.token_urlsafe(TOKEN_BYTES)
    expires = now + LIFETIME
    session.add(RunToken(run_id=run_id, token_hash=token_hash(token), created_at=now, expires_at=expires))
    await session.commit()
    return token, expires


async def run_of(sessions: async_sessionmaker[AsyncSession], token: str, now: datetime | None = None) -> str | None:
    """Return the run of a valid token; None for a token unknown or expired, or whose run ended past the grace."""
    now = now or datetime.now(UTC)
    async with sessions() as session:
        found = await session.execute(
            select(RunToken.expires_at, Run.id, Run.status, Run.ended_at)
            .join(Run, Run.id == RunToken.run_id)
            .where(RunToken.token_hash == token_hash(token))
        )
        row = found.first()
    if row is None or not live(row.status, row.ended_at, now) or (aware(row.expires_at) or now) <= now:
        return None
    return row.id
