"""
A breaking upgrade of the hosted factory, the API's side (`docs/spec/upgrades.md`, On the hosted factory).

A deploy whose upgrade is breaking prepares it before the new version is in place (`scripts/breaking_deploy.py`, the
routes in `fact.api.routers.breaking_upgrades`), since the old workers could not record their runs' ends on the new API.

- `prepare` records the upgrade (`BreakingUpgrade`), which holds every start from then on (`fact.api.upgrade_hold`),
  then records each open run to start again (an `upgrade_restarts` row of cause `breaking`, the drain limit's
  pending ones taken over) and only then asks it to stop gracefully on its own version (a cancel).
- `advance` moves it on, at each of the deploy's reads and each call of a project's runner: while the upgrade is open
  it records and stops a run started meanwhile, and a run not stopped `upgrade.stop_limit` after it was asked is
  terminated in Temporal, which needs no worker; an upgrade open for `EXPIRY` ends `expired`.
- `carry_out`: the API started on the version an open upgrade puts in place, so it is carried out.
- `withdraw`: the deploy failed, and the version still running goes on.

Once it ended, the task of each recorded run starts again when a runner of its project next says it serves the API's
version (`fact.api.upgrade_restarts`), the new one or, withdrawn or expired, the one still running. After one carried
out, nothing else of a project starts before that either (`fact.api.upgrade_hold`): its older runner's workers cannot
call this API. Every time is the API's.
"""

from datetime import datetime

from fact.api.upgrade_hold import CARRIED_OUT, aware, is_open, latest
from fact.api.upgrade_restarts import BREAKING, REASONS, ask_to_stop, cancel, move_on, pending
from fact.core.enums import OPEN_RUN_STATUSES
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Run
from fact.core.version_models import BreakingUpgrade, UpgradeRestart
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

log = get_logger(__name__)

WITHDRAWN, EXPIRED = "withdrawn", "expired"  # the outcomes beside `CARRIED_OUT`


class UpgradeOut(BaseModel):
    """A breaking upgrade: what it puts in place over what, why it is breaking, and how it ended."""

    factory_sha: str
    from_sha: str
    reasons: list[str]
    prepared_at: datetime
    ended_at: datetime | None
    outcome: str | None  # `carried_out`, `withdrawn` or `expired`; None while open


class UpgradeStateOut(BaseModel):
    """What the deploy waits on: the open upgrade, and the runs still open, of every version."""

    now: datetime  # the API's clock
    upgrade: UpgradeOut | None  # the upgrade prepared last, open or ended; None when there never was one
    open: bool  # whether it holds the factory now
    open_runs: int  # the deploy goes on once none is left
    pending_restarts: int  # recorded runs whose task has not started again yet


def upgrade_out(row: BreakingUpgrade) -> UpgradeOut:
    return UpgradeOut(
        factory_sha=row.factory_sha,
        from_sha=row.from_sha,
        reasons=row.reasons.splitlines(),
        prepared_at=aware(row.prepared_at),
        ended_at=None if row.ended_at is None else aware(row.ended_at),
        outcome=row.outcome,
    )


async def state_of(session: AsyncSession) -> UpgradeStateOut:
    row = await latest(session)
    now = utcnow()
    open_runs = await session.scalar(select(func.count()).select_from(Run).where(Run.status.in_(OPEN_RUN_STATUSES)))
    pending = await session.scalar(
        select(func.count()).where(UpgradeRestart.cause == BREAKING, UpgradeRestart.done_at.is_(None))
    )
    return UpgradeStateOut(
        now=now,
        upgrade=None if row is None else upgrade_out(row),
        open=is_open(row, now),
        open_runs=open_runs or 0,
        pending_restarts=pending or 0,
    )


async def prepare(state: State, factory_sha: str, from_sha: str, reasons: list[str]) -> None:
    """Hold the factory for an upgrade to `factory_sha`, then record and stop every open run; a repeat changes nothing."""
    async with state.sessions() as session:
        found = await latest(session)
        if found is not None and is_open(found, utcnow()):
            found.factory_sha, found.reasons = factory_sha, "\n".join(reasons)  # a newer deploy's: the same hold
        else:
            if found is not None and found.ended_at is None:  # past its hour and never ended: it did by itself
                found.ended_at, found.outcome = utcnow(), EXPIRED
            row = BreakingUpgrade(
                factory_sha=factory_sha, from_sha=from_sha, reasons="\n".join(reasons), prepared_at=utcnow()
            )
            session.add(row)
        # the runs past the drain limit waiting to start again: they would be refused while held, so the upgrade's
        await session.execute(update(UpgradeRestart).where(UpgradeRestart.done_at.is_(None)).values(cause=BREAKING))
        await session.commit()  # held from here: nothing new starts
        log.warning("breaking_upgrade_prepared", factory_sha=factory_sha, from_sha=from_sha, reasons=reasons)
        await _stop_open(state, session)


async def _stop_open(state: State, session: AsyncSession) -> None:
    """Record each open run the upgrade has not yet, then ask it to stop: a run is recorded before it is stopped."""
    recorded = select(UpgradeRestart.run_id).where(UpgradeRestart.cause == BREAKING, UpgradeRestart.done_at.is_(None))
    query = select(Run.id).where(Run.status.in_(OPEN_RUN_STATUSES), Run.id.not_in(recorded))
    for run_id in list(await session.scalars(query)):
        row = await session.get(UpgradeRestart, run_id)
        if row is None:
            await ask_to_stop(state, session, run_id, BREAKING)
        else:  # the drain limit's: its stop limit counts again from this stop
            row.cause, row.stop_at, row.forced_at = BREAKING, utcnow(), None
            await session.commit()
            await cancel(state, session, run_id, REASONS[BREAKING])


async def carry_out(state: State) -> None:
    """End the open upgrade to the API's own version, if any, as carried out: this API runs what it puts in place."""
    api_sha, _ = state.factory_version
    async with state.sessions() as session:
        found = await latest(session)
        if found is not None and is_open(found, utcnow()) and found.factory_sha == api_sha:
            await _end(session, found, CARRIED_OUT)


async def withdraw(state: State) -> None:
    """End the open upgrade, if any, as withdrawn: its tasks start again on the version still running."""
    async with state.sessions() as session:
        found = await latest(session)
        if found is not None and is_open(found, utcnow()):
            await _end(session, found, WITHDRAWN)


async def _end(session: AsyncSession, upgrade: BreakingUpgrade, outcome: str) -> None:
    upgrade.ended_at, upgrade.outcome = utcnow(), outcome
    await session.commit()
    log.warning("breaking_upgrade_ended", factory_sha=upgrade.factory_sha, outcome=outcome)


async def advance(state: State) -> None:
    """Move the upgrade on: expire it, or stop what started meanwhile and terminate past the stop limit."""
    async with state.sessions() as session:
        found = await latest(session)
        now = utcnow()
        if found is None or found.ended_at is not None:
            return
        if not is_open(found, now):
            await _end(session, found, EXPIRED)
            return
        await _stop_open(state, session)
        stopped = await pending(session)
    for run_id, _ in stopped:
        await move_on(state, run_id, restarts=False)
