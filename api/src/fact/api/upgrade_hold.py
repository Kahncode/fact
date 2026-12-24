"""
A breaking upgrade's hold (`docs/spec/upgrades.md`, On the hosted factory): while one is open, nothing new starts.

A hosted deploy prepares a breaking upgrade before the new version is in place (`fact.api.breaking_upgrade`). While it
is open, every start the halt refuses is refused too (`refuse_if_held`, which `start_task` calls first), and
`start_next` starts no task and grants no slot (`fact.api.scheduler`), each with a reason of its own. It is open from
`prepared_at` until it ends (carried out, withdrawn), and for `EXPIRY` at most: a deploy that died never leaves the
factory held, whatever calls the API meanwhile. The halt's row is never read for it nor written.

One carried out goes on holding each project (`project_hold`) until a runner of its serves the new version, current for
the project (`Project.served_at`), and for that same hour at most: until then its workflows run on the old version, whose workers
this API refuses.
"""

from datetime import UTC, datetime, timedelta

from fact.api import factory_halt
from fact.core.model_columns import utcnow
from fact.core.models import Project
from fact.core.scheduler import Hold
from fact.core.version_models import BreakingUpgrade
from fastapi import HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

EXPIRY = timedelta(hours=1)  # an upgrade neither carried out nor withdrawn by then withdraws itself
CARRIED_OUT = "carried_out"  # the outcome of an upgrade whose version is in place
SHORT = 12  # the characters of a commit the detail names


def aware(value: datetime) -> datetime:
    """SQLite gives back naive times: every time stored here is UTC."""
    return value if value.tzinfo else value.replace(tzinfo=UTC)


class UpgradeHoldOut(BaseModel):
    """An open breaking upgrade: the commit it puts in place, since when, and when it withdraws itself."""

    factory_sha: str
    prepared_at: datetime
    expires_at: datetime

    def detail(self) -> str:
        """Say it: `fact is upgrading to 0123456789ab since 2026-12-19 10:00 UTC; work resumes by itself`."""
        since = f"{self.prepared_at.astimezone(UTC):%Y-%m-%d %H:%M} UTC"
        return f"fact is upgrading to {self.factory_sha[:SHORT]} since {since}; work resumes by itself"


async def latest(session: AsyncSession) -> BreakingUpgrade | None:
    """Return the breaking upgrade prepared last, open or ended; None when there never was one."""
    query = select(BreakingUpgrade).order_by(BreakingUpgrade.prepared_at.desc(), BreakingUpgrade.id.desc()).limit(1)
    return await session.scalar(query)


def is_open(upgrade: BreakingUpgrade | None, now: datetime) -> bool:
    """Whether `upgrade` holds the factory at `now`: not ended, and prepared less than `EXPIRY` ago."""
    return upgrade is not None and upgrade.ended_at is None and now - aware(upgrade.prepared_at) < EXPIRY


async def open_upgrade(session: AsyncSession) -> BreakingUpgrade | None:
    """Return the breaking upgrade holding the factory now, None when none does."""
    found = await latest(session)
    return found if is_open(found, utcnow()) else None


def hold_out(upgrade: BreakingUpgrade) -> UpgradeHoldOut:
    prepared = aware(upgrade.prepared_at)
    return UpgradeHoldOut(factory_sha=upgrade.factory_sha, prepared_at=prepared, expires_at=prepared + EXPIRY)


async def read(session: AsyncSession) -> UpgradeHoldOut | None:
    """Return the breaking upgrade holding the factory, None when none does."""
    found = await open_upgrade(session)
    return None if found is None else hold_out(found)


async def refuse_if_held(session: AsyncSession) -> None:
    """Refuse a start (409) while the factory is halted or a breaking upgrade holds it, naming which and since when."""
    await factory_halt.refuse_if_halted(session)
    if (found := await read(session)) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Not started: {found.detail()}")


async def project_hold(session: AsyncSession, project: str) -> str | None:
    """Why nothing of `project` starts since the last breaking upgrade: no runner of its serves its version yet."""
    upgrade = await latest(session)
    if upgrade is None or upgrade.outcome != CARRIED_OUT or upgrade.ended_at is None:
        return None
    if utcnow() - aware(upgrade.prepared_at) >= EXPIRY:
        return None
    served = await session.scalar(select(Project.served_at).where(Project.name == project))
    if served is not None and aware(served) >= aware(upgrade.ended_at):
        return None
    return f"fact upgraded to {upgrade.factory_sha[:SHORT]}: no runner of {project} runs that version yet"


async def refuse_if_unserved(session: AsyncSession, project: str) -> None:
    """Refuse a start (409) of a project no runner serves on the API's version yet, after a breaking upgrade."""
    if (why := await project_hold(session, project)) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Not started: {why}")


async def start_hold(session: AsyncSession, project: str) -> tuple[Hold, str] | None:
    """Return what holds every start of `project` and why: the factory's halt, a breaking upgrade, or None."""
    if (halted := await factory_halt.read(session)) is not None:
        return Hold.HALTED, halted.detail()
    if (upgrading := await read(session)) is not None:
        return Hold.UPGRADING, upgrading.detail()
    if (unserved := await project_hold(session, project)) is not None:
        return Hold.UPGRADING, unserved
    return None
