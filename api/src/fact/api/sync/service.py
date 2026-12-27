"""
The task sync service: a pass over each project when it is due, a few at once, until asked to stop.

Every `task_sync.look_seconds` one query says whether there is anything to do (`fact.api.sync.due.look`): a project due,
an issue left on the to-read list (what the API answered a webhook for and did not read before a restart, and failed
reads due again: `fact.api.sync.read_list`), or a check on people's devices (`fact.api.push`; the API has no timers, so it
is looked for here, and the API sends). Finding nothing, it locks and writes nothing. It takes the projects due (`fact.api.sync.hold`), those going live first,
then the ones due the longest, `task_sync.passes_at_once` at a time; the projects going live have as many places of
their own, so a first sync never waits for the others' passes. A pass that ends makes it look again at once.

Taking a project sets when it is due next: `interval` after now, give or take `task_sync.interval_jitter` of it at
random, so projects due together do not stay together. A pass (`fact.api.sync.project_pass`) that its time box cut, or a
stop of the service, leaves its project due at once; one whose process died does too, once its hold expires; a first
sync that failed is due after its growing wait. An exception ends that project's pass alone, is logged at error level
(so reported), and its next pass comes on the interval. Two passes over one project never overlap, whichever instance
runs them.

Beside the passes, it does the work that is about no project once a day (`fact.api.sync.daily`) and checks in to the
`temporal` monitor while Temporal answers (`fact.api.sync.temporal_monitor`).

On a stop (`stop` set: a signal, `fact dev`'s stop file) the time boxes pass at once, so each phase ends at its next
check; whatever has not ended after `GRACE_S` is cancelled.
"""

import asyncio
import contextlib
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import httpx
from fact.api.sync.budget import Deadline
from fact.api.sync.daily import run_daily
from fact.api.sync.due import DueProject, awake_projects, due_projects, is_due, look
from fact.api.sync.first_sync import failed
from fact.api.sync.hold import Hold
from fact.api.sync.project_pass import pass_project
from fact.api.sync.read_and_start import read_left
from fact.api.sync.read_list import ListReader
from fact.api.sync.renewal import LostHoldError
from fact.api.sync.run import SyncReport
from fact.api.sync.temporal_monitor import check_temporal
from fact.core.error_monitors import TEMPORAL_CHECK_IN_SECONDS
from fact.core.github.app import GitHubApp
from fact.core.logging import get_logger
from fact.core.push_models import PushCheck
from starlette.datastructures import State

log = get_logger(__name__)

PUSH_TIMEOUT_S = 60.0  # the API sends before it answers
PUSH_PATH = "/api/v1/push/deliveries"
GRACE_S = 10.0  # how long a stop waits for the passes to end before cancelling them
DAILY_RETRY_S = 300.0  # how soon the day's work is tried again after a failure


def _now() -> datetime:
    return datetime.now(UTC)


def _spread() -> float:
    return random.uniform(-1, 1)  # noqa: S311 - to spread the passes, no secret


@dataclass
class Service:
    state: State  # what `start_next` needs, as the API's `app.state`
    app: GitHubApp | None  # None: the GitHub App is not configured, issues are not read
    interval: float  # seconds from a pass's start to its project's next one
    box: float  # a pass's time box
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    clock: Callable[[], datetime] = _now
    spread: Callable[[], float] = _spread  # -1 to 1: where in `interval_jitter` a next pass falls
    api: httpx.AsyncClient | None = None  # who sends what is due on people's devices; None: nobody
    passes: dict[asyncio.Task[None], DueProject] = field(default_factory=dict)  # those this process runs now
    sending: asyncio.Task[None] | None = None  # the call to the API going
    reading: asyncio.Task[None] | None = None  # the read of what is left on the to-read list going

    def next_due(self) -> datetime:
        """Return when a project whose pass starts now is due again."""
        share = 1 + self.state.settings.task_sync.interval_jitter * self.spread()
        return self.clock() + timedelta(seconds=self.interval * share)


async def run_pass(svc: Service, hold: Hold) -> None:
    """Run the pass over the project `hold` took, and free it, due again when it should be. Never raises but a cancel."""
    deadline, due_at = Deadline(svc.box, stopped=svc.stop.is_set), None
    try:
        async with hold.held():
            report = await pass_project(svc.state, svc.app, deadline, hold.name)
            await _ask_for_push(svc, report)
        if svc.stop.is_set() or not report.finished:  # cut: the next one goes on at once
            due_at = svc.clock()
        elif report.retry_at is not None:
            due_at = report.retry_at
        _log_report(hold.name, report)
    except LostHoldError:  # another pass took the project over: it is its now
        return
    except asyncio.CancelledError:
        await hold.release(due_at=svc.clock())
        raise
    except Exception as exc:
        log.exception("task_sync_pass_failed", project=hold.name)
        due_at = await _first_sync_failed(svc, hold.name, repr(exc))
    try:
        await hold.release(due_at=due_at)
    except Exception:  # the database cannot be reached: the hold expires, and the project is due
        log.exception("task_sync_release_failed", project=hold.name)


async def _first_sync_failed(svc: Service, project: str, why: str) -> datetime | None:
    """Count the failure when the project's first sync was asked for; return when to try it again."""
    try:
        async with svc.state.sessions() as session:
            return await failed(session, project, svc.state.settings.task_sync, svc.clock(), why)
    except Exception:
        log.exception("task_sync_service_failed", project=project)
        return None


async def _ask_for_push(svc: Service, report: SyncReport) -> None:
    """Have the devices of the project's people looked at, for what no event told: a role lost, say."""
    if not report.project_id:  # the project is gone
        return
    people = {user_id for user_id, _ in report.access.resolved} if report.access else set()
    async with svc.state.sessions() as session, session.begin():
        session.add(PushCheck(project_id=report.project_id, due_at=svc.clock()))
        session.add_all(PushCheck(user_id=user_id, due_at=svc.clock()) for user_id in people)


async def start_due(svc: Service) -> None:
    """Take the projects due that have a place, and start their passes."""
    at_once = svc.state.settings.task_sync.passes_at_once
    new = sum(project.new for project in svc.passes.values())
    free = 2 * at_once - len(svc.passes)
    others = at_once - (len(svc.passes) - new)  # places left to the projects that are not new
    if free <= 0:
        return
    async with svc.state.sessions() as session:
        found = await due_projects(session, svc.clock(), free)
    for project in found:
        if not project.new and others <= 0:
            continue
        hold = Hold(svc.state.sessions, project.name, svc.clock)
        if not await hold.take(is_due(svc.clock()), next_due=svc.next_due()):  # another instance took it
            continue
        others -= not project.new
        svc.passes[asyncio.create_task(run_pass(svc, hold))] = project


async def deliver_due(svc: Service) -> None:
    """Have the API do the checks due on people's devices (`fact.api.push.delivery`)."""
    if svc.api is None:
        return
    try:
        (await svc.api.post(PUSH_PATH, timeout=PUSH_TIMEOUT_S)).raise_for_status()
    except httpx.HTTPError as exc:  # the API restarts, say: the checks stay due
        log.warning("push_deliveries_failed", error=str(exc))
    except Exception:
        log.exception("push_deliveries_failed")


async def read_listed(svc: Service, app: GitHubApp) -> None:
    """Read the issues left on the to-read list, beside the passes."""
    settings = svc.state.settings
    reader = ListReader(settings, svc.state.sessions, app, settings.task_sync.rate_floor, svc.stop.is_set)
    try:
        await read_left(svc.state, reader)
    except Exception:  # the database cannot be reached, say: what is left stays on the list
        log.exception("tasks_to_read_look_failed")


async def look_once(svc: Service) -> None:
    """Look for what is due and start it: one query when nothing is."""
    async with svc.state.sessions() as session:
        found = await look(session, svc.clock())
    if found.push and (svc.sending is None or svc.sending.done()):
        svc.sending = asyncio.create_task(deliver_due(svc))
    if found.listed and svc.app is not None and (svc.reading is None or svc.reading.done()):
        svc.reading = asyncio.create_task(read_listed(svc, svc.app))
    if found.project:
        await start_due(svc)


async def _look_until_stopped(svc: Service) -> None:
    """Look every `look_seconds`, and as soon as a pass ends, until the service stops; then let the passes end."""
    stopping = asyncio.ensure_future(svc.stop.wait())
    try:
        while not svc.stop.is_set():
            try:
                await look_once(svc)
            except Exception:  # the database cannot be reached, say: the service stays up
                log.exception("task_sync_service_failed")
            wait = svc.state.settings.task_sync.look_seconds
            await asyncio.wait({stopping, *svc.passes}, timeout=wait, return_when=asyncio.FIRST_COMPLETED)
            for ended in [each for each in svc.passes if each.done()]:
                del svc.passes[ended]
        await _ended(svc)
    finally:
        stopping.cancel()
        for task in _started(svc):
            task.cancel()
        await _ended(svc)


def _started(svc: Service) -> set[asyncio.Task[None]]:
    return {*svc.passes, *(task for task in (svc.sending, svc.reading) if task is not None)}


async def _ended(svc: Service) -> None:
    if started := _started(svc):
        await asyncio.wait(started)


async def _sleep(stop: asyncio.Event, seconds: float) -> None:
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), seconds)


async def daily_work(svc: Service) -> None:
    """Do the work that is about no project once a day, until the service stops."""
    while not svc.stop.is_set():
        try:
            wait = (await run_daily(svc.state, svc.clock(), svc.stop.is_set)).total_seconds()
        except Exception:
            log.exception("task_sync_daily_failed")
            wait = DAILY_RETRY_S
        await _sleep(svc.stop, wait)


async def temporal_check_ins(svc: Service) -> None:
    """Check in to the `temporal` monitor on its interval while Temporal answers, until the service stops."""
    while not svc.stop.is_set():
        await check_temporal(svc.state.temporal)
        await _sleep(svc.stop, TEMPORAL_CHECK_IN_SECONDS)


async def serve(svc: Service, grace: float = GRACE_S) -> None:
    """Run the passes, the day's work and the check-ins until `svc.stop` is set, then let them end within `grace` seconds."""
    work = asyncio.gather(_look_until_stopped(svc), daily_work(svc), temporal_check_ins(svc))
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


async def pass_all(svc: Service) -> bool:
    """Give every project that is not quiet one pass, due or not, a few at once; False when another pass held one."""
    places = asyncio.Semaphore(svc.state.settings.task_sync.passes_at_once)

    async def one(name: str) -> bool:
        async with places:
            hold = Hold(svc.state.sessions, name, svc.clock)
            if not await hold.take(next_due=svc.next_due()):
                log.warning("task_sync_project_held", project=name)
                return False
            await run_pass(svc, hold)
            return True

    async with svc.state.sessions() as session:
        names = await awake_projects(session)
    return all(await asyncio.gather(*(one(name) for name in names)))


def _log_report(project: str, report: SyncReport) -> None:
    log.info(
        "task_sync_done",
        project=project,
        finished=report.finished,
        repos=[(c.repo, c.issues, c.not_modified) for c in report.changes],
        compared=[(c.repo, c.tasks, c.differed, c.unlisted) for c in report.compared if c.pages],
        read=report.listed.read,
        gone=report.listed.gone,
        closed_parents=report.closed_parents,
        held=report.held,
        resolved=report.resolved,
        held_notified=report.held_notified,
        reconciled=report.reconciled,
        access=len(report.access.resolved) if report.access else 0,
        first_synced=report.first_synced,
        started=report.started,
    )
