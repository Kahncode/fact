"""
A breaking upgrade of the hosted factory, the API's side (`docs/spec/upgrades.md`, On the hosted factory).

A deploy whose upgrade is breaking prepares it before the new version is in place (`scripts/breaking_deploy.py`, the
routes in `fact.api.routers.breaking_upgrades`), since the old workers could not record their runs' ends on the new API.

- `prepare` records the upgrade (`BreakingUpgrade`), which holds every start from then on (`fact.api.upgrade_hold`),
  then records each open run to start again (an `upgrade_restarts` row of cause `breaking`, the cloud upgrade's
  pending ones taken over) and only then asks it to stop gracefully on its own version (a cancel, `REASON`).
- `advance` moves it on, at each of the deploy's reads and each check of the control worker (`served`): while the
  upgrade is open it records and stops a run started meanwhile; a run not stopped `upgrade.stop_limit` after it was
  asked is terminated in Temporal, which needs no worker (`force_stop`); an upgrade open for `EXPIRY` ends `expired`;
  once the upgrade ended, the task of each recorded run that shows `stopped` starts again as a restart
  (`restart_of`, with its handoff note unless it was terminated), held by a pause and the budget, and a run that ended another way is only
  recorded. A person's halt holds the restarts until it is released, and is never touched.
- `served`: the control worker serves the API's version, so an open upgrade to it is carried out.
- `withdraw`: the deploy failed; the tasks start again on the version still running.

An upgrade ends, committed, before any restart starts, so its own hold never refuses them. Every time is the API's.
"""

from datetime import datetime
from http import HTTPStatus

from fact.api import factory_halt
from fact.api.routers.human import force_stop
from fact.api.routers.run_start import RunStart, start_task
from fact.api.scheduler import start_all
from fact.api.temporal import run_client
from fact.api.upgrade_hold import aware, is_open, latest
from fact.core.enums import RunOutcome, RunStatus
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run
from fact.core.version_models import BreakingUpgrade, UpgradeRestart
from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State
from temporalio.service import RPCError

log = get_logger(__name__)

CAUSE = "breaking"  # the `upgrade_restarts` rows of a breaking upgrade
REASON = "breaking upgrade"  # the stop's reason, which the run's handoff note carries
CARRIED_OUT, WITHDRAWN, EXPIRED = "carried_out", "withdrawn", "expired"
OPEN = (RunStatus.QUEUED, RunStatus.RUNNING, RunStatus.WAITING)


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
    open_runs = await session.scalar(select(func.count()).select_from(Run).where(Run.status.in_(OPEN)))
    pending = await session.scalar(
        select(func.count()).where(UpgradeRestart.cause == CAUSE, UpgradeRestart.done_at.is_(None))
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
        # the cloud upgrade's runs waiting to start again: theirs would be refused while held, so the upgrade's
        await session.execute(update(UpgradeRestart).where(UpgradeRestart.done_at.is_(None)).values(cause=CAUSE))
        await session.commit()  # held from here: nothing new starts
        log.warning("breaking_upgrade_prepared", factory_sha=factory_sha, from_sha=from_sha, reasons=reasons)
        await _stop_open(state, session)


async def _stop_open(state: State, session: AsyncSession) -> None:
    """Record each open run the upgrade has not yet, then ask it to stop: a run is recorded before it is stopped."""
    recorded = select(UpgradeRestart.run_id).where(UpgradeRestart.cause == CAUSE, UpgradeRestart.done_at.is_(None))
    runs = list(await session.scalars(select(Run).where(Run.status.in_(OPEN), Run.id.not_in(recorded))))
    if not runs:
        return
    now = utcnow()
    for run in runs:
        if (row := await session.get(UpgradeRestart, run.id)) is None:
            session.add(UpgradeRestart(run_id=run.id, cause=CAUSE, stop_at=now))
        else:  # the cloud upgrade's: its stop limit counts again from this stop
            row.cause, row.stop_at, row.forced_at = CAUSE, now, None
    await session.commit()
    for run in runs:
        try:
            client = await run_client(state.temporal, session, state.settings, run)
            await client.get_workflow_handle(run.workflow_id).cancel(reason=REASON)
        except (RPCError, HTTPException) as exc:  # terminated at the stop limit instead
            log.warning("breaking_upgrade_stop_failed", run_id=run.id, error=str(exc))
            continue
        log.info("run_stopped", run_id=run.id, reason=REASON)


async def served(state: State, factory_sha: str) -> None:
    """Carry out an open upgrade to `factory_sha`, the API's own version, which the control worker now serves."""
    api_sha, _ = state.factory_version
    async with state.sessions() as session:
        found = await latest(session)
        if found is not None and is_open(found, utcnow()) and found.factory_sha == factory_sha == api_sha:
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
    """Move the upgrade on: stop what started, terminate past the stop limit, expire it, restart once it ended."""
    async with state.sessions() as session:
        found = await latest(session)
        now = utcnow()
        if found is not None and found.ended_at is None and not is_open(found, now):
            await _end(session, found, EXPIRED)
        held = is_open(found, now)
        if held:
            await _stop_open(state, session)
        rows = (
            await session.execute(
                select(UpgradeRestart, Run)
                .join(Run, Run.id == UpgradeRestart.run_id)
                .where(UpgradeRestart.cause == CAUSE, UpgradeRestart.done_at.is_(None))
                .order_by(Run.created_at, Run.id)
            )
        ).all()
        started = False
        for restart, run in rows:
            if run.status in OPEN:
                await _terminate_late(state, session, restart, run, now)
            elif not held:
                started = await _start_again(state, session, restart, run) or started
    if started:
        await start_all(state)  # the pools fill again, as after a halt's release


async def _terminate_late(
    state: State, session: AsyncSession, restart: UpgradeRestart, run: Run, now: datetime
) -> None:
    """Terminate a run not stopped within the stop limit: in Temporal, with no worker; tried again at the next call."""
    if restart.forced_at is not None or now - aware(restart.stop_at) < state.settings.upgrade.stop_limit:
        return
    try:
        client = await run_client(state.temporal, session, state.settings, run)
        await force_stop(state.settings, session, run, client.get_workflow_handle(run.workflow_id), REASON)
    except (RPCError, HTTPException) as exc:
        log.warning("breaking_upgrade_terminate_failed", run_id=run.id, error=str(exc))
        return
    restart.forced_at = utcnow()
    await session.commit()
    log.warning("breaking_upgrade_terminated", run_id=run.id, stop_limit=str(state.settings.upgrade.stop_limit))


async def _start_again(state: State, session: AsyncSession, restart: UpgradeRestart, run: Run) -> bool:
    """Start the task of a run that ended `stopped` again; return whether it started. A halt keeps it for later."""
    if await factory_halt.read(session) is not None:
        return False  # a person's halt: it starts once released, at a later call
    note = None
    if run.outcome != RunOutcome.STOPPED:
        note = f"ended {run.outcome or 'with no outcome'}"
    else:
        project = await session.scalar(select(Project.name).where(Project.id == run.project_id))
        handoff = restart.forced_at is None
        body = RunStart(task_key=run.task_key, project=project, override_deps=True, handoff=handoff, restart_of=run.id)
        try:
            await start_task(state, body, session)
        except HTTPException as exc:
            if exc.status_code >= HTTPStatus.INTERNAL_SERVER_ERROR:  # Temporal out of reach: tried again later
                log.warning("breaking_upgrade_restart_failed", run_id=run.id, error=str(exc.detail))
                return False
            note = str(exc.detail)  # refused: the task was closed, already has a run, its config broke
        except RPCError as exc:  # Temporal did not take it: tried again at the next call
            log.warning("breaking_upgrade_restart_failed", run_id=run.id, error=str(exc))
            return False
    restart.done_at, restart.note = utcnow(), note
    await session.commit()
    log.info("breaking_upgrade_restarted", run_id=run.id, task_key=run.task_key, note=note)
    return note is None
