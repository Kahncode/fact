"""
Subscription usage windows of each harness account, such as Claude Code's `five_hour` and `seven_day`.

The database is their single source of truth (`docs/spec/19-cloud.md`, Usage limits belong to the harness account).
`PUT /usage/{account}` upserts the windows a runner saw (by account and window name, the newest report winning), from
an agent step's stream or from the account's usage read, whose outcome it then carries (`read`, `fact.api.usage_reads`).
A runner reads the stored windows each round (`GET /runner/usage/{account}`) and decides its pause from them, and
claims the account's read before calling the endpoint (`POST /runner/usage/{account}/claim`), granted to one caller per
interval. `GET /usage` lists every account's windows. Only window state is stored: never a token.
"""

from datetime import UTC, datetime
from typing import Annotated

from fact.api import usage_reads
from fact.api.auth import RUNNER, USER
from fact.api.auth.authenticator import Caller
from fact.api.auth.policy import factory_admin, runner
from fact.api.deps import get_session
from fact.core.models import UsageWindow, utcnow
from fact.core.usage_models import UsageAccount
from fastapi import APIRouter, Depends, Path, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]
Account = Annotated[str, Path(pattern=r"^[a-z0-9_-]{1,50}$")]
MAX_WINDOWS = 20


class WindowIn(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    utilization: float = Field(ge=0)
    resets_at: datetime
    rejected: bool = False


class UsageReport(BaseModel):
    windows: list[WindowIn] = Field(max_length=MAX_WINDOWS)
    read: usage_reads.ReadOutcome | None = None  # the outcome of the account's read, when these windows come from it


class WindowOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    account: str
    window: str
    utilization: float
    resets_at: datetime
    updated_at: datetime
    rejected: bool = False

    @field_validator("resets_at", "updated_at")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        """SQLite returns naive datetimes: they are UTC."""
        return value if value.tzinfo else value.replace(tzinfo=UTC)


async def _rows(session: AsyncSession, account: str | None = None) -> list[WindowOut]:
    query = select(UsageWindow).order_by(UsageWindow.account, UsageWindow.window)
    if account is not None:
        query = query.where(UsageWindow.account == account)
    return [WindowOut.model_validate(w) for w in (await session.scalars(query)).all()]


async def _upsert(
    session: AsyncSession, account: str, windows: list[WindowIn], read: usage_reads.ReadOutcome | None
) -> None:
    existing = {w.window: w for w in await session.scalars(select(UsageWindow).where(UsageWindow.account == account))}
    now = utcnow()
    for window in windows:
        row = existing.get(window.name)
        if row is None:
            row = existing[window.name] = UsageWindow(account=account, window=window.name)
            session.add(row)
        row.utilization, row.resets_at, row.rejected = window.utilization, window.resets_at, window.rejected
        row.updated_at = now
    if read is not None:
        await usage_reads.record_read(session, account, read, now)
    await session.commit()


@router.put("/usage/{account}", dependencies=[RUNNER, runner()])
async def report_usage(account: Account, body: UsageReport, session: Session) -> list[WindowOut]:
    """Record the windows a runner saw for `account`, and its read's outcome; windows not mentioned stay."""
    try:
        await _upsert(session, account, body.windows, body.read)
    except IntegrityError:  # another runner's report created the same window first: update it instead
        await session.rollback()
        await _upsert(session, account, body.windows, body.read)
    return await _rows(session, account)


class AccountUsage(BaseModel):
    """An account's stored windows and its shared read: when it was last read, when it may be read next."""

    account: str
    windows: list[WindowOut]
    read_at: datetime | None = None
    next_read_at: datetime | None = None
    read_claimed_until: datetime | None = None
    last_error: str | None = None


class ReadClaim(BaseModel):
    granted: bool  # this caller reads the endpoint now, then writes the windows with the outcome
    next_read_at: datetime | None = None
    read_claimed_until: datetime | None = None


async def _account(session: AsyncSession, account: str) -> AccountUsage:
    row = await session.get(UsageAccount, account, populate_existing=True)
    return AccountUsage(
        account=account,
        windows=await _rows(session, account),
        read_at=usage_reads.aware(row.read_at) if row else None,
        next_read_at=usage_reads.aware(row.next_read_at) if row else None,
        read_claimed_until=usage_reads.aware(row.read_claimed_until) if row else None,
        last_error=row.last_error if row else None,
    )


@router.get("/runner/usage/{account}", dependencies=[RUNNER, runner()])
async def account_usage(account: Account, session: Session) -> AccountUsage:
    """Return the account's stored windows, which every runner of it decides its pause from, and its read's state."""
    return await _account(session, account)


@router.post("/runner/usage/{account}/claim", dependencies=[RUNNER, runner()])
async def claim_read(account: Account, request: Request, session: Session) -> ReadClaim:
    """Grant the account's usage read to this caller: one per interval for the factory, none before `next_read_at`."""
    caller: Caller | None = getattr(request.state, "caller", None)
    granted = await usage_reads.claim(session, account, caller.machine_id if caller else None, utcnow())
    state = await _account(session, account)
    return ReadClaim(granted=granted, next_read_at=state.next_read_at, read_claimed_until=state.read_claimed_until)


@router.get("/usage", dependencies=[USER, factory_admin()])
async def list_usage(session: Session) -> list[WindowOut]:
    """Every account's windows, by account and window name."""
    return await _rows(session)
