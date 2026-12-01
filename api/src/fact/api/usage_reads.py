"""
One usage read per harness account per interval, for the whole factory (`docs/spec/19-cloud.md`, Usage limits).

Only runners hold the credentials, so a runner reads the account's usage endpoint, but only once the API granted it
the read (`claim`): one caller per `READ_INTERVAL`, every machine and worker generation included, and none before the
account's `next_read_at`. The claim is one conditional `UPDATE` (or the row's first `INSERT`), so two callers racing
for it cannot both win. The winner writes the windows with the read's outcome (`record_read`): a success clears the
failures; a 429 moves `next_read_at` to its `Retry-After` (at least the interval), else, as for a 403 or any other
error, to an exponential backoff capped at `MAX_BACKOFF`. Everyone else uses the stored windows.
"""

from datetime import UTC, datetime, timedelta
from typing import Literal

from fact.core.logging import get_logger
from fact.core.usage_models import UsageAccount
from pydantic import BaseModel, Field
from sqlalchemy import or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

READ_INTERVAL = timedelta(minutes=5)  # one read per account per interval
CLAIM_TTL = timedelta(minutes=1)  # the winner's time to read and write the result; then anyone may claim again
MAX_BACKOFF = timedelta(hours=1)
MAX_RETRY_AFTER_S = 86_400
TOO_MANY_REQUESTS = 429


class ReadOutcome(BaseModel):
    """How the granted read went: `ok`, or refused (`status` 429 or 403, `retry_after`) or failed (`error`)."""

    result: Literal["ok", "refused", "failed"]
    status: int | None = None  # the endpoint's HTTP status when it refused
    retry_after: float | None = Field(default=None, ge=0, le=MAX_RETRY_AFTER_S)  # seconds, from `Retry-After`
    error: str | None = Field(default=None, max_length=2000)


def aware(value: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes: they are UTC."""
    return value if value is None or value.tzinfo else value.replace(tzinfo=UTC)


def backoff(failures: int) -> timedelta:
    """Return the wait after `failures` refused reads in a row: the interval doubled each time, at most an hour."""
    return min(READ_INTERVAL * 2 ** max(failures, 0), MAX_BACKOFF)


async def claim(session: AsyncSession, account: str, machine: str | None, now: datetime) -> bool:
    """Grant the account's read to this caller if it is due and nobody holds it; atomically."""
    due = (
        update(UsageAccount)
        .where(
            UsageAccount.account == account,
            or_(UsageAccount.next_read_at.is_(None), UsageAccount.next_read_at <= now),
            or_(UsageAccount.read_claimed_until.is_(None), UsageAccount.read_claimed_until <= now),
        )
        .values(read_claimed_until=now + CLAIM_TTL, next_read_at=now + READ_INTERVAL, claimed_by=machine)
    )
    granted = (await session.execute(due)).rowcount == 1
    if granted or await session.get(UsageAccount, account) is not None:
        await session.commit()
        return granted
    session.add(
        UsageAccount(
            account=account,
            read_claimed_until=now + CLAIM_TTL,
            next_read_at=now + READ_INTERVAL,
            claimed_by=machine,
        )
    )
    try:
        await session.commit()
    except IntegrityError:  # another caller created the row, and so won the claim, first
        await session.rollback()
        return False
    return True


async def record_read(session: AsyncSession, account: str, outcome: ReadOutcome, now: datetime) -> None:
    """Store how the granted read went and when the next one may be: the caller commits."""
    row = await session.get(UsageAccount, account)
    if row is None:
        row = UsageAccount(account=account, failures=0)
        session.add(row)
    row.read_claimed_until = None
    if outcome.result == "ok":
        row.read_at, row.failures, row.last_error = now, 0, None
        claimed = aware(row.next_read_at)  # the claim already set the next interval
        row.next_read_at = claimed if claimed is not None and claimed > now else now + READ_INTERVAL
        return
    row.failures = (row.failures or 0) + 1
    wait = backoff(row.failures)
    if outcome.status == TOO_MANY_REQUESTS and outcome.retry_after is not None:
        wait = max(timedelta(seconds=outcome.retry_after), READ_INTERVAL)
    row.next_read_at = now + wait
    row.last_error = outcome.error or f"{outcome.result} {outcome.status or ''}".strip()
    log.warning(
        "usage_read_refused",
        account=account,
        status=outcome.status,
        error=row.last_error,
        failures=row.failures,
        next_read_at=row.next_read_at.isoformat(),
    )
