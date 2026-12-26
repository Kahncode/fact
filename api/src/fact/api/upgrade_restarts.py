"""
The runs an upgrade stops to start their tasks again on the current version (`docs/spec/upgrades.md`, Upgrades, 4 and 5).

A project's own runner asks for it: once it serves the API's version it says so every `upgrade.poll_seconds`
(`fact.cli.upgrade_served`, `POST /runner/upgrade/served`), and `serve` then moves on that project's runs alone. A
runner serves a version some project refused (its `.fact/` or an image fails) without it, so Temporal is asked which
version is current in the project's namespace (`_current`): a run is asked to stop, and its task starts again, only once
the deployment it runs on, the project's workflows or fact's built-in ones, has the API's version current. Sooner, the
restart would land on the old version again.

- a run still open on another version `upgrade.drain_limit` after that version stopped being current (recorded with the
  version, `FactoryVersion.superseded_at`) is asked to stop gracefully on it, reason `upgrade`;
- a run asked to stop and still open `upgrade.stop_limit` later is terminated in Temporal, which needs no worker;
- the task of a run that shows `stopped` starts again as a restart (`restart_of`, held by a pool's pause and the
  project's budget, with its handoff note unless it was terminated); a run that ended another way is only recorded. So
  do the runs a breaking upgrade stopped (cause `breaking`, `fact.api.breaking_upgrade`), once it ended.

Several runners of a project ask at once, and one may ask again while a call works: the database decides. The run's row
(`UpgradeRestart`, its key) is inserted once, and who inserts it stops the run; who claims the row (`claimed_at`, an
atomic update) terminates it or starts its task. A claim older than `CLAIM_LEASE` is of a call that died, and is taken
over: the task of a run it had started already is not started twice. A refused start (4xx) is recorded as the row's
note and not retried; Temporal out of reach is tried again at the next call. While a breaking upgrade is open nothing
here moves, and a person's halt holds the restarts until it is released. Every time is the API's.
"""

from datetime import datetime, timedelta
from http import HTTPStatus

from fact.api import factory_halt
from fact.api.routers.human import force_stop
from fact.api.routers.run_start import RunStart, start_task
from fact.api.scheduler import start_ready
from fact.api.temporal import connect_temporal, run_client
from fact.api.upgrade_hold import aware, is_open, latest, project_hold
from fact.api.versions import current_build
from fact.core.activity_contract import workflow_queue
from fact.core.builtin_workflows import builtin_queue
from fact.core.db import changed_rows
from fact.core.enums import RunOutcome, RunStatus
from fact.core.generations import SHORT_SHA
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run
from fact.core.temporal_namespaces import project_namespace
from fact.core.version_models import BreakingUpgrade, FactoryVersion, UpgradeRestart
from fastapi import HTTPException
from sqlalchemy import NotNullable, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State
from temporalio.service import RPCError

log = get_logger(__name__)

OPEN = (RunStatus.QUEUED, RunStatus.RUNNING, RunStatus.WAITING)
DRAIN_LIMIT, BREAKING = "drain_limit", "breaking"  # `UpgradeRestart.cause`
# the stop's reason by cause, which the run's handoff note carries
REASONS = {DRAIN_LIMIT: "upgrade", BREAKING: "breaking upgrade"}
OWN, BUILT_IN = False, True  # a deployment of the project, by the `runs.built_in` of its runs
CLAIM_LEASE = timedelta(minutes=10)  # longer than any start takes: an older claim is of a call that died


async def serve(state: State, projects: list[str]) -> None:
    """Move on the upgrade of each of `projects`, whose runner serves the API's version: what is current on it alone."""
    for name in projects:
        async with state.sessions() as session:
            upgrade = await latest(session)
            if is_open(upgrade, utcnow()):
                return
            project = await session.scalar(select(Project).where(Project.name == name))
            if project is None:
                continue
            project_id = project.id  # a stop another call recorded first rolls back, which expires every row
            unserved = _unserved(project, upgrade)
            drained = await _drained(state, session, project_id)
            if not (unserved or drained or await pending(session, project_id)):
                continue  # nothing to move on: Temporal is not asked
            current = await _current(state, name)
            if fill := unserved and OWN in current:
                project.served_at = utcnow()
                await session.commit()
            for run_id, built_in in drained:
                if built_in in current:
                    await ask_to_stop(state, session, run_id, DRAIN_LIMIT)
            stopped = await pending(session, project_id)
            held = await project_hold(session, name) is not None  # a start would be refused, and recorded as such
        for run_id, built_in in stopped:
            fill = await move_on(state, run_id, restarts=built_in in current and not held) or fill
        if fill:
            await start_ready(state, name)  # its pools fill again, as after a halt's release


def _unserved(project: Project, upgrade: BreakingUpgrade | None) -> bool:
    """Whether the project is not recorded as served since the last breaking upgrade ended (`upgrade_hold`)."""
    if upgrade is None or upgrade.ended_at is None:
        return False
    return project.served_at is None or aware(project.served_at) < aware(upgrade.ended_at)


async def _current(state: State, project: str) -> set[bool]:
    """
    Return which of the project's deployments have the API's version current: `OWN` workflows, `BUILT_IN` ones.

    Neither while Temporal cannot be asked: the next call asks again.
    """
    prefix, found = f"{state.factory_version[0][:SHORT_SHA]}+", set()
    try:
        client = await connect_temporal(state.temporal, project_namespace(project))
        for built_in, deployment in ((OWN, workflow_queue(project)), (BUILT_IN, builtin_queue(project))):
            if (await current_build(client, deployment) or "").startswith(prefix):
                found.add(built_in)
    except (RPCError, HTTPException) as exc:
        log.warning("upgrade_current_unknown", project=project, error=str(exc))
        return set()
    return found


async def _superseded(session: AsyncSession) -> dict[str, datetime | None]:
    """Each recorded version's short SHA to when it stopped being current, and `""` to the earliest `current_at`."""
    versions = (await session.scalars(select(FactoryVersion))).all()
    found = {v.factory_sha[:SHORT_SHA]: None if v.superseded_at is None else aware(v.superseded_at) for v in versions}
    # a version the API never recorded is older than every one it did: it stopped being current by the first one
    found[""] = min((aware(v.current_at) for v in versions), default=None)
    return found


async def _drained(state: State, session: AsyncSession, project_id: int) -> list[tuple[str, bool]]:
    """Return the project's open runs past the drain limit on an older version, not asked to stop yet: id, built in."""
    current, _ = state.factory_version
    query = (
        select(Run.id, Run.built_in, NotNullable(Run.worker_version))
        .outerjoin(UpgradeRestart, UpgradeRestart.run_id == Run.id)
        .where(
            Run.project_id == project_id,
            Run.status.in_(OPEN),
            Run.worker_version.is_not(None),
            ~Run.worker_version.startswith(f"{current[:SHORT_SHA]}+", autoescape=True),
            UpgradeRestart.run_id.is_(None),
        )
        .order_by(Run.created_at, Run.id)
    )
    older = (await session.execute(query)).all()
    if not older:
        return []
    superseded, now, found = await _superseded(session), utcnow(), []
    for run_id, built_in, version in older:
        since = superseded.get(version.partition("+")[0], superseded[""])
        if since is not None and now - since >= state.settings.upgrade.drain_limit:
            found.append((run_id, built_in))
    return found


async def ask_to_stop(state: State, session: AsyncSession, run_id: str, cause: str) -> None:
    """Record the run's restart, then ask it to stop gracefully; a run another call recorded is that call's to stop."""
    session.add(UpgradeRestart(run_id=run_id, cause=cause, stop_at=utcnow()))
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        return
    await cancel(state, session, run_id, REASONS[cause])


async def cancel(state: State, session: AsyncSession, run_id: str, reason: str) -> None:
    """Ask the run to stop gracefully; one that cannot be asked is terminated at the stop limit instead."""
    run = await session.get(Run, run_id)
    if run is None:  # a recorded run is never deleted
        return
    try:
        client = await run_client(state.temporal, session, run)
        await client.get_workflow_handle(run.workflow_id).cancel(reason=reason)
    except (RPCError, HTTPException) as exc:
        log.warning("upgrade_stop_failed", run_id=run_id, error=str(exc))
        return
    log.info("run_stopped", run_id=run_id, reason=reason)


async def pending(session: AsyncSession, project_id: int | None = None) -> list[tuple[str, bool]]:
    """
    Return the runs an upgrade stopped whose task has not started again yet, oldest first: a project's, or every.

    Each with whether it is of a built-in workflow (`runs.built_in`).
    """
    query = (
        select(Run.id, Run.built_in)
        .join(UpgradeRestart, UpgradeRestart.run_id == Run.id)
        .where(UpgradeRestart.done_at.is_(None))
        .order_by(Run.created_at, Run.id)
    )
    if project_id is not None:
        query = query.where(Run.project_id == project_id)
    return [(run_id, built_in) for run_id, built_in in await session.execute(query)]


async def move_on(state: State, run_id: str, *, restarts: bool) -> bool:
    """
    Terminate a recorded run past the stop limit; with `restarts`, start the task of an ended one again.

    Return whether its task started. In a session of its own: a refused start leaves nothing of the next run's.
    """
    async with state.sessions() as session:
        restart, run = await session.get(UpgradeRestart, run_id), await session.get(Run, run_id)
        if restart is None or run is None:
            return False
        if run.status in OPEN:
            await _terminate_late(state, session, restart, run)
            return False
        return restarts and await _start_again(state, session, restart, run)


async def _claim(session: AsyncSession, run_id: str) -> bool:
    """Take the run's row to act on it alone; False when another call has it, or finished with it."""
    now = utcnow()
    free = or_(UpgradeRestart.claimed_at.is_(None), UpgradeRestart.claimed_at < now - CLAIM_LEASE)
    query = update(UpgradeRestart).where(UpgradeRestart.run_id == run_id, UpgradeRestart.done_at.is_(None), free)
    taken = await changed_rows(session, query.values(claimed_at=now).execution_options(synchronize_session=False))
    await session.commit()
    return taken == 1


async def _release(session: AsyncSession, run_id: str, **recorded: object) -> None:
    """Give the row back, with what the call did (`forced_at`, `done_at`, `note`)."""
    query = update(UpgradeRestart).where(UpgradeRestart.run_id == run_id).values(claimed_at=None, **recorded)
    await session.execute(query.execution_options(synchronize_session=False))
    await session.commit()


async def _terminate_late(state: State, session: AsyncSession, restart: UpgradeRestart, run: Run) -> None:
    """Terminate a run not stopped within the stop limit: in Temporal, with no worker; tried again at the next call."""
    limit, run_id, reason = state.settings.upgrade.stop_limit, run.id, REASONS[restart.cause]
    if restart.forced_at is not None or utcnow() - aware(restart.stop_at) < limit or not await _claim(session, run_id):
        return
    try:
        client = await run_client(state.temporal, session, run)
        await force_stop(state.settings, session, run, client.get_workflow_handle(run.workflow_id), reason)
    except (RPCError, HTTPException) as exc:
        log.warning("upgrade_terminate_failed", run_id=run_id, error=str(exc))
        await _release(session, run_id)
        return
    await _release(session, run_id, forced_at=utcnow())
    log.warning("upgrade_terminated", run_id=run_id, stop_limit=str(limit))


async def _started_since(session: AsyncSession, run: Run, claimed_at: datetime) -> bool:
    """Whether a call that died after claiming the run's restart at `claimed_at` had started its task already."""
    query = select(Run.id).where(
        Run.project_id == run.project_id,
        Run.task_key == run.task_key,
        Run.dry.is_(False),
        Run.created_at >= claimed_at,
        Run.id != run.id,
    )
    return await session.scalar(query.limit(1)) is not None


async def _start_again(state: State, session: AsyncSession, restart: UpgradeRestart, run: Run) -> bool:
    """Start the task of a run that ended `stopped` again; return whether it started. A halt keeps it for later."""
    if await factory_halt.read(session) is not None:
        return False  # a person's halt: it starts once released, at a later call
    run_id, died = run.id, restart.claimed_at
    if not await _claim(session, run_id):
        return False
    note, started = None, False
    if run.outcome != RunOutcome.STOPPED:
        note = f"ended {run.outcome or 'with no outcome'}"
    elif died is None or not await _started_since(session, run, died):
        project = await session.scalar(select(Project.name).where(Project.id == run.project_id))
        handoff = restart.forced_at is None  # terminated: it wrote no note
        body = RunStart(task_key=run.task_key, project=project, override_deps=True, handoff=handoff, restart_of=run_id)
        try:
            await start_task(state, body, session)
            started = True
        except (HTTPException, RPCError) as exc:
            if not isinstance(exc, HTTPException) or exc.status_code >= HTTPStatus.INTERNAL_SERVER_ERROR:
                log.warning("upgrade_restart_failed", run_id=run_id, error=str(exc))
                await _release(session, run_id)  # Temporal out of reach: tried again at the next call
                return False
            note = str(exc.detail)  # refused: the task was closed, already has a run, its config broke
    await _release(session, run_id, done_at=utcnow(), note=note)
    log.info("upgrade_restarted", run_id=run_id, note=note, started=started)
    return started
