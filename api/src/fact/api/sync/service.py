"""
The task sync service: a full pass on its interval, the first syncs and Temporal's check-in, until asked to stop.

Full passes (`full_pass`): the service takes the `full_pass` lease (`fact.api.sync.lease`), so two instances on one
database never run one at a time, and reads on its row when the last pass started and whether it ended. A pass is due
`interval` seconds after the last one started; one that never ended (its process was stopped or died) is due at once,
its open Sentry check-in closed `ok` as the new pass takes over. The pass checks in to the `sync` monitor at its start
and its end (`fact.core.error_monitors`). An exception ends that pass, is logged at error level (so reported) and
checked in `error`; the service stays up, and the next pass is due on the interval as after any end.

While it reads, the pass names on its lease the task repository it reads, and skips the one a first sync reads
(`claim`). First syncs (`fact.api.sync.first_sync_run`) are looked for every `task_sync.first_sync_poll_seconds`,
beside the full pass, one at a time. As often, it reads what is left on the to-read list (`fact.api.sync.read_list`):
what the API answered a webhook for and did not read before a restart, and failed reads due again. Beside them, it checks in to the `temporal` monitor while Temporal answers
(`fact.api.sync.temporal_monitor`).

The API has no timers, so what is due on people's devices (`fact.api.push`) is looked for here too, every `PUSH_POLL_S`
seconds: one read of an index, and a call to the API when a check is due, which sends. A full pass's end asks for a
check of everyone, for what no event told (a role lost, say).

On a stop (`stop` set: a signal, `fact dev`'s stop file) the time boxes pass at once, so each phase ends at its next
check; whatever has not ended after `GRACE_S` is cancelled. A pass stopped so never ended, and starts again at the next
start of the service.
"""

import asyncio
import contextlib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import httpx
from fact.api.push.checks import any_due
from fact.api.sync.budget import Claim, Deadline
from fact.api.sync.first_sync_run import run_next
from fact.api.sync.full_pass import sync_and_start
from fact.api.sync.lease import FIRST_SYNC, FULL_PASS, Lease, LostLeaseError, holder_id, live_subject
from fact.api.sync.read_and_start import read_left
from fact.api.sync.read_list import ListReader
from fact.api.sync.run import SyncReport
from fact.api.sync.temporal_monitor import check_temporal
from fact.core.error_monitors import TEMPORAL_CHECK_IN_SECONDS, pass_ended, pass_started
from fact.core.github.app import GitHubApp
from fact.core.logging import get_logger
from fact.core.push_models import PushCheck
from fact.core.task_mirror_models import SyncLease
from starlette.datastructures import State

log = get_logger(__name__)

POLL_S = 30.0  # how soon a service whose full pass lease another holds looks again
READ_POLL_S = 5.0  # how often the to-read list is looked at for what is left on it
PUSH_POLL_S = 5.0  # how often what is due on people's devices is looked for
PUSH_TIMEOUT_S = 60.0  # the API sends before it answers
PUSH_PATH = "/api/v1/push/deliveries"
GRACE_S = 10.0  # how long a stop waits for the passes to end before cancelling them


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass
class Service:
    state: State  # what `start_next` needs, as the API's `app.state`
    app: GitHubApp | None  # None: the GitHub App is not configured, issues are not read
    interval: float  # seconds from a full pass's start to the next one's
    box: float  # a full pass's time box, and each of a first sync's
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    holder: str = field(default_factory=holder_id)
    clock: Callable[[], datetime] = _now
    api: httpx.AsyncClient | None = None  # who sends what is due on people's devices; None: nobody

    def lease(self, name: str) -> Lease:
        return Lease(self.state.sessions, name, self.holder, self.clock)


def due_in(row: SyncLease | None, interval: float, now: datetime) -> float:
    """Return the seconds until the next full pass is due: 0 when none ever started or the last one never ended."""
    if row is None or row.started_at is None or row.ended_at is None:
        return 0.0
    return max(0.0, (row.started_at + timedelta(seconds=interval) - now).total_seconds())


def full_pass_claim(svc: Service, lease: Lease) -> Claim:
    """Name the repository the full pass reads on its lease; refuse the one a first sync reads now."""

    async def claim(repo: str) -> bool:
        subject = repo.lower() or None
        await lease.update(subject=subject)
        if subject is None:
            return True
        async with svc.state.sessions() as session:
            return await live_subject(session, FIRST_SYNC, svc.clock()) != subject

    return claim


async def full_pass(svc: Service, *, force: bool = False) -> float | None:
    """
    Run a full pass if one is due (`force`: whatever the interval); return the seconds until the next one is due.

    None: another instance holds the lease.
    """
    lease = svc.lease(FULL_PASS)
    if not await lease.acquire():
        return None
    row = await lease.row()
    if (wait := due_in(row, svc.interval, svc.clock())) > 0 and not force:
        await lease.release()
        return wait
    if row is not None and row.ended_at is None and row.check_in_id:  # cut by a restart: this pass takes over
        pass_ended(row.check_in_id, ok=True)
    started, check_in_id = svc.clock(), pass_started()
    await lease.update(started_at=started, ended_at=None, check_in_id=check_in_id)
    await _run(svc, lease, check_in_id)
    return due_in(await lease.row(), svc.interval, svc.clock())


async def _run(svc: Service, lease: Lease, check_in_id: str | None) -> None:
    """Run the pass under the lease and record how it ended; a pass the service stopped is left cut."""
    deadline = Deadline(svc.box, stopped=svc.stop.is_set)
    try:
        async with lease.held():
            report = await sync_and_start(svc.state, svc.app, deadline, claim=full_pass_claim(svc, lease))
    except LostLeaseError:  # another instance took the lease over: the pass is its now
        return
    except asyncio.CancelledError:
        await lease.release()
        raise
    except Exception:
        log.exception("task_sync_pass_failed")
        pass_ended(check_in_id, ok=False)
        await lease.release(ended_at=svc.clock(), check_in_id=None)
        return
    if svc.stop.is_set():  # its time box passed with the stop: the next start runs it again
        await lease.release()
        return
    async with svc.state.sessions() as session, session.begin():
        session.add(PushCheck(due_at=svc.clock()))
    pass_ended(check_in_id, ok=True)
    await lease.release(ended_at=svc.clock(), check_in_id=None)
    _log_report(report)


async def _sleep(stop: asyncio.Event, seconds: float) -> None:
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), seconds)


async def full_passes(svc: Service) -> None:
    """Run each full pass when it is due, until the service stops."""
    while not svc.stop.is_set():
        try:
            wait = await full_pass(svc)
        except Exception:  # the database cannot be reached, say: the service stays up
            log.exception("task_sync_service_failed")
            wait = POLL_S
        await _sleep(svc.stop, POLL_S if wait is None else wait)


async def first_syncs(svc: Service) -> None:
    """Run the first syncs asked for, one at a time, until the service stops."""
    if svc.app is None:  # no GitHub App: no issue can be read
        return
    lease = svc.lease(FIRST_SYNC)
    poll = svc.state.settings.task_sync.first_sync_poll_seconds
    while not svc.stop.is_set():
        done = None
        try:
            done = await run_next(svc.state, svc.app, lease, svc.box, svc.stop.is_set)
        except Exception:
            log.exception("task_sync_first_sync_failed")
        if done is None:  # one read whole: another may be waiting
            await _sleep(svc.stop, poll)


async def left_reads(svc: Service) -> None:
    """Read the issues left on the to-read list, until the service stops."""
    if svc.app is None:  # no GitHub App: no issue can be read
        return
    settings = svc.state.settings
    reader = ListReader(settings, svc.state.sessions, svc.app, settings.task_sync.rate_floor, svc.stop.is_set)
    while not svc.stop.is_set():
        try:
            await read_left(svc.state, reader)
        except Exception:  # the database cannot be reached, say: the service stays up
            log.exception("tasks_to_read_look_failed")
        await _sleep(svc.stop, READ_POLL_S)


async def deliver_due(svc: Service) -> None:
    """Have the API do the checks due on people's devices, if any is (`fact.api.push.delivery`)."""
    if svc.api is None:
        return
    async with svc.state.sessions() as session:
        due = await any_due(session, svc.clock())
    if due:
        (await svc.api.post(PUSH_PATH, timeout=PUSH_TIMEOUT_S)).raise_for_status()


async def push_deliveries(svc: Service) -> None:
    """Look for checks due on people's devices until the service stops."""
    while not svc.stop.is_set():
        try:
            await deliver_due(svc)
        except httpx.HTTPError as exc:  # the API restarts, say: the checks stay due
            log.warning("push_deliveries_failed", error=str(exc))
        except Exception:
            log.exception("push_deliveries_failed")
        await _sleep(svc.stop, PUSH_POLL_S)


async def temporal_check_ins(svc: Service) -> None:
    """Check in to the `temporal` monitor on its interval while Temporal answers, until the service stops."""
    while not svc.stop.is_set():
        await check_temporal(svc.state.temporal)
        await _sleep(svc.stop, TEMPORAL_CHECK_IN_SECONDS)


async def serve(svc: Service, grace: float = GRACE_S) -> None:
    """Do all the service's work until `svc.stop` is set, then let it end within `grace` seconds."""
    work = asyncio.gather(
        full_passes(svc), first_syncs(svc), left_reads(svc), push_deliveries(svc), temporal_check_ins(svc)
    )
    stopping = asyncio.ensure_future(svc.stop.wait())
    try:
        await asyncio.wait({work, stopping}, return_when=asyncio.FIRST_COMPLETED)
        if not work.done():
            log.info("task_sync_stopping")
            await asyncio.wait({work}, timeout=grace)
        if not work.done():
            work.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await work
    finally:
        stopping.cancel()


def _log_report(report: SyncReport) -> None:
    log.info(
        "task_sync_done",
        finished=report.finished,
        repos=[(c.repo, c.issues, c.not_modified) for c in report.changes],
        compared=[(c.repo, c.tasks, c.differed, c.unlisted) for c in report.compared if c.pages],
        read=report.listed.read,
        gone=report.listed.gone,
        closed_parents=report.closed_parents,
        held=report.held,
        resolved=report.resolved,
        held_notified=report.held_notified,
        pruned_deliveries=report.pruned_deliveries,
        reconciled=report.reconciled,
        access=len(report.access.resolved) if report.access else 0,
        started=report.started,
        files_deleted=len(report.files_deleted),
    )
