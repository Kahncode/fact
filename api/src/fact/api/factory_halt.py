"""
The kill switch's halt (`docs/spec/operations.md`, Kill switch): while the factory is halted, nothing new starts.

One row in `factory_halt` (`id` 1: when, who, why), so it survives every restart; none means not halted. While it
exists, `start_next` starts no task and grants no slot (`fact.api.scheduler`), and every start, a person's included, is
refused (409) by `refuse_if_halted`, which `start_task` calls first. Runs already going are never touched. Setting it
and releasing it are `PUT` and `DELETE /api/v1/admin/halt` (`fact.api.routers.admin_halt`); releasing fills every pool.
"""

from datetime import UTC, datetime

from fact.core.model_columns import utcnow
from fact.core.scheduler_models import FactoryHalt
from fastapi import HTTPException, status
from pydantic import BaseModel, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

HALT_ID = 1
HALT_REASON_MAX_CHARS = 2000  # a person's reason; longer is refused (422), never cut
RELEASE_HINT = "a factory admin releases it on Admin's Danger zone page"


class HaltOut(BaseModel):
    """The factory's halt: since when, who set it and why."""

    halted_at: datetime
    set_by: str  # a person's GitHub login, `signed in locally`, or `service token`
    reason: str

    @field_validator("halted_at")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        """SQLite returns naive datetimes: they are UTC."""
        return value if value.tzinfo else value.replace(tzinfo=UTC)

    def detail(self) -> str:
        """Say it: `the factory is halted since 2026-12-13 10:00 UTC by ada: a bad release`."""
        since = f"{self.halted_at.astimezone(UTC):%Y-%m-%d %H:%M} UTC"
        return f"the factory is halted since {since} by {self.set_by}: {self.reason}"


async def read(session: AsyncSession) -> HaltOut | None:
    """Return the factory's halt, None when it is not halted."""
    row = await session.get(FactoryHalt, HALT_ID)
    return None if row is None else HaltOut(halted_at=row.halted_at, set_by=row.set_by, reason=row.reason)


async def halt(session: AsyncSession, set_by: str, reason: str) -> tuple[HaltOut, bool]:
    """Halt the factory (the caller commits); a halt already set stays as it is. Return it and whether it is new."""
    if (found := await read(session)) is not None:
        return found, False
    row = FactoryHalt(id=HALT_ID, halted_at=utcnow(), set_by=set_by, reason=reason)
    session.add(row)
    await session.flush()
    return HaltOut(halted_at=row.halted_at, set_by=row.set_by, reason=row.reason), True


async def release(session: AsyncSession) -> HaltOut | None:
    """Release the halt (the caller commits); return the one released, None when the factory was not halted."""
    row = await session.get(FactoryHalt, HALT_ID)
    if row is None:
        return None
    released = HaltOut(halted_at=row.halted_at, set_by=row.set_by, reason=row.reason)
    await session.delete(row)
    await session.flush()
    return released


async def refuse_if_halted(session: AsyncSession) -> None:
    """Refuse a start (409) while the factory is halted, naming the halt and its time."""
    if (found := await read(session)) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Not started: {found.detail()}; {RELEASE_HINT}")
