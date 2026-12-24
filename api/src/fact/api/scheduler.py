"""
`start_next(project)`: start the project's next task from the task mirror. Nothing ticks: it runs on events.

A project's runs use all the pools it declares, by priority (`fact.core.pool_choice`); a pool is keyed
`<project>/<pool>` and serves its project alone (`fact.api.pools`). A pool's `max_concurrent_runs` counts the runs
holding one of its slots, on every machine of the pool. `start_next`:

1. takes the project's database lease (`fact.api.project_lock`: a lease row on SQLite, an advisory lock on Postgres); a
   call that finds it held returns at once and the holder runs once more for it; the holder renews the lease before
   each re-read and start;
2. grants nothing while the factory is halted or upgrading (`fact.api.upgrade_hold`); else grants a slot (the
   `slot_granted` signal, which names its pool) to the oldest run asking for one whose budget does not hold it and that
   a pool takes (its pause, its cap, its runners' free slots: `pick_for`), as runs already going go before new work,
   even while the scheduler is off: once a hold ends, the runs it held go first;
3. starts no new task while the scheduler is off (dev only, `fact.api.scheduler_switch`), unless `ignore_switch`
   (`POST /scheduler/run-next`), or while the project is paused (`projects.paused`; runs already going continue);
4. starts nothing while none of its pools takes a run (`pick`): each paused (`fact.api.pool_pauses`), at its cap, or
   its connected runners advertising no free slot (`fact.api.capacity`: none connected, or every free slot taken since
   their last heartbeat). The reason says which, pool by pool, before any candidate is read;
5. starts nothing when no candidate is ready (`fact.api.candidates`, in start order); with no candidate and no run
   asking for a slot, it starts a background run instead: a scoring run (`fact.api.scoring_starts`), else a
   benchmark run of an open fill (`fact.api.benchmark_starts`);
6. re-reads each candidate in turn (an issue is hydrated into the mirror, then checked there again; an internal task
   is read again by the start itself) and starts the first still valid through `start_task` (`POST /runs` with
   `scheduled: true`), which picks its pool and refuses (409) one closed, held or taken since: it goes on with the
   next. A start or a grant takes one of the free slots a runner advertised (`capacity.take`) until that runner's next
   heartbeat.

It grants or starts at most one; `start_ready` calls it until it does neither. Callers (`start_ready`): a run ending
(`run_ended`, which first holds an issue that reached the failure cap), a hydrate that changed a task, a runner whose
heartbeat brought a pool's capacity back (`PUT /runner/heartbeat`), a person clearing a pool's pause (`DELETE
/pools/{project}/{pool}/pause`), the end of each task sync pass (`start_all`, which also catches a pause that ended),
`fact scheduler on`, and `fact scheduler run-next` (one `start_next` per project).

`preview` is `fact scheduler status`: the same candidates in start order with the pool each would run on or why it
waits, and each pool's load; it never calls GitHub.
"""

from collections.abc import Collection
from datetime import UTC, datetime

import httpx
from fact.api import capacity, upgrade_hold
from fact.api.benchmark_starts import start_background
from fact.api.candidates import candidates, ready_tasks, still_ready
from fact.api.failure_cap import hold_failure_capped
from fact.api.mirror.hydrate import hydrate
from fact.api.mirror.repos import synced_repos
from fact.api.pool_loads import pool_loads
from fact.api.pools import Member, project_member
from fact.api.project_lock import Lease, project_lease
from fact.api.projects import registered
from fact.api.routers.run_start import RunStart, RunStarted, start_task
from fact.api.run_counts import slot_requests
from fact.api.scheduler_switch import is_on
from fact.api.slots import grant
from fact.core.github import GitHubAppConfigError, GitHubError
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.pool_choice import pick, pick_for
from fact.core.scheduler import (
    Hold,
    PlannedRequest,
    PlannedTask,
    PoolLoad,
    ProjectLoad,
    ReadyTask,
    SlotRequest,
)
from fact.core.settings import Settings
from fact.core.start_queue import queue
from fact.core.tasks import is_issue
from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from starlette.datastructures import State

log = get_logger(__name__)

OFF = "the scheduler is off"
BUSY = "another start_next holds the project: it runs again for this call"
PAUSED = "the project is paused"
LEASE_LOST = "the project's lease expired and another start_next took it"


class Skipped(BaseModel):
    task_key: str
    reason: str  # why the re-read or the start refused it (or the grant, for a run asking for a slot)


class NextStart(BaseModel):
    """What one `start_next` did for a project: the run it started, the candidates it passed over, or why nothing."""

    project: str
    started: list[RunStarted] = Field(default_factory=list)
    granted: list[str] = Field(default_factory=list)  # the run given a slot it asked for, before any new task
    skipped: list[Skipped] = Field(default_factory=list)
    reason: str = ""  # why nothing (more) started: off, busy, no pool takes a run (each one's reason), nothing ready
    hold: Hold | None = None  # what holds every pool, or the factory: POOL_PAUSED, CAP, RUNNERS, HALTED, UPGRADING


class SchedulerPreview(BaseModel):
    # the runs asking for a slot, oldest first: `start_next` grants them before it starts any task
    requests: list[PlannedRequest] = Field(default_factory=list)
    tasks: list[PlannedTask] = Field(default_factory=list)  # in the order `start_next` would start them
    # each runner pool's priority, cap, runs and connected runners (`hold`: why they take none)
    pools: list[PoolLoad] = Field(default_factory=list)
    projects: list[ProjectLoad] = Field(default_factory=list)  # each project's active runs


async def start_next(state: State, project: str, *, ignore_switch: bool = False) -> NextStart:
    """Start the project's next ready task on the pool that takes it, if one does and a re-read allows it."""
    async with state.sessions() as session:
        held = await upgrade_hold.start_hold(session, project)
    if held is not None:  # the kill switch or a breaking upgrade: no task starts and no slot is granted
        return NextStart(project=project, reason=held[1], hold=held[0])
    lease = project_lease(state.sessions, project)
    if not await lease.acquire():
        return NextStart(project=project, reason=BUSY)
    try:
        result = await _next(state, project, lease, ignore_switch=ignore_switch)
        while not await lease.release():  # a call came meanwhile: do its work too
            more = await _next(state, project, lease, ignore_switch=ignore_switch)
            result = result.model_copy(
                update={
                    "started": [*result.started, *more.started],
                    "granted": [*result.granted, *more.granted],
                    "skipped": [*result.skipped, *more.skipped],
                }
            )
    except BaseException:
        await lease.drop()
        raise
    return result


async def _next(state: State, project: str, lease: Lease, *, ignore_switch: bool) -> NextStart:
    settings: Settings = state.settings
    async with state.sessions() as session:
        member = await project_member(settings, session, project)
        if member is None:
            return NextStart(project=project, reason=f"no project {project}")
        pools = await pool_loads(session, member.pools)
        requests = [r for r in await slot_requests(session, [project]) if not _over_budget(member, r)]
    skipped: list[Skipped] = []
    if requests and (granted := await _grant_first(state, member, pools, requests, lease, skipped)) is not None:
        return granted
    if reason := await _no_new_task(state, member, ignore_switch=ignore_switch):
        return NextStart(project=project, skipped=skipped, reason=reason)
    picked = pick(pools)
    if picked.pool is None:
        return NextStart(project=project, skipped=skipped, reason=picked.detail, hold=picked.hold)
    async with state.sessions() as session:
        found = await candidates(settings, session, member)
    if not found:  # nothing waits: a background run may take the slot, never while a run asks for one back
        held = member.incompatible or member.over_budget
        if requests or held or (begun := await start_background(state, [project])) is None:
            return NextStart(project=project, skipped=skipped, reason="nothing ready")
        started = NextStart(project=project, started=[begun], skipped=skipped)
    else:
        started = await _first_valid(state, member, found, lease)
    if started.started and (pool := started.started[0].pool) is not None:
        async with state.sessions() as session:
            await capacity.take(session, pool, datetime.now(UTC))
    return started.model_copy(update={"skipped": [*skipped, *started.skipped]})


def _over_budget(member: Member, request: SlotRequest) -> bool:
    """Whether the project's daily budget holds the run asking for a slot (`fact.api.run_holds`)."""
    created = request.created_at or request.asked_at
    return member.spend is not None and member.spend.holds(by_person=request.by_person, created_at=created)


async def _no_new_task(state: State, member: Member, *, ignore_switch: bool) -> str:
    """Why the project starts no new task, whatever runs already going got: the switch off (dev only), or paused."""
    if not ignore_switch and state.settings.is_dev_environment():
        async with state.sessions() as session:
            if not await is_on(session):
                return OFF
    return PAUSED if member.paused else ""


async def _grant_first(  # noqa: PLR0913, PLR0917 - the pass's facts
    state: State,
    member: Member,
    pools: list[PoolLoad],
    requests: list[SlotRequest],
    lease: Lease,
    skipped: list[Skipped],
) -> NextStart | None:
    """Grant a slot to the oldest run asking for one that a pool takes; None when none did (new tasks may start then)."""
    declared = {p.name: p for p in member.pools}
    for request in requests:
        picked = pick_for(request, pools).pool
        if picked is None:  # every pool's pause, cap or runners hold it: it waits, oldest first
            continue
        if not await lease.renew():
            return NextStart(project=member.project, skipped=skipped, reason=LEASE_LOST)
        if why := await grant(state, request, declared[picked.pool]):
            skipped.append(Skipped(task_key=request.task_key, reason=f"run {request.run_id}: {why}"))
            continue
        return NextStart(project=member.project, granted=[request.run_id], skipped=skipped)
    return None


async def _first_valid(state: State, member: Member, found: list[ReadyTask], lease: Lease) -> NextStart:
    """Re-read the candidates in turn and start the first still valid, renewing the lease before each step."""
    project, skipped = member.project, list[Skipped]()
    for task in found:
        if not await lease.renew():  # it outran the lease and another call holds it now: leave the start to that one
            return NextStart(project=project, skipped=skipped, reason=LEASE_LOST)
        if why := await _reread(state, member, task):
            skipped.append(Skipped(task_key=task.task_key, reason=why))
            continue
        if not await lease.renew():
            return NextStart(project=project, skipped=skipped, reason=LEASE_LOST)
        started = await _start(state, task, skipped)
        if started is not None:
            return NextStart(project=project, started=[started], skipped=skipped)
    return NextStart(project=project, skipped=skipped, reason="no candidate was still ready")


async def _reread(state: State, member: Member, task: ReadyTask) -> str:
    """Hydrate an issue into the mirror and check it there again; "" when it may start (an internal task: the start reads it)."""
    if not is_issue(task.task_key):
        return ""
    settings: Settings = state.settings
    try:
        app = github_app.shared_app(settings)
        async with state.sessions() as session:
            synced = await synced_repos(session, settings, await registered(session))
            await hydrate(session, app, synced, task.task_key)
            await session.commit()
            ok = await still_ready(settings, session, member, task.task_key)
    except (GitHubAppConfigError, GitHubError, httpx.HTTPError, IntegrityError) as exc:
        log.warning("scheduled_reread_failed", task_key=task.task_key, error=str(exc))
        return f"cannot read it again: {exc}"
    return "" if ok else "changed since the mirror read it"


async def _start(state: State, task: ReadyTask, skipped: list[Skipped]) -> RunStarted | None:
    body = RunStart(task_key=task.task_key, project=task.project, scheduled=True)
    try:
        async with state.sessions() as session:
            run = await start_task(state, body, session)
    except HTTPException as exc:  # refused (closed, held or taken since the read, or its pools filled), Temporal down
        log.warning("scheduled_start_refused", task_key=task.task_key, status=exc.status_code, detail=exc.detail)
        skipped.append(Skipped(task_key=task.task_key, reason=str(exc.detail)))
        return None
    except Exception as exc:
        log.exception("scheduled_start_failed", task_key=task.task_key, project=task.project)
        skipped.append(Skipped(task_key=task.task_key, reason=str(exc)))
        return None
    log.info("scheduled_run_started", task_key=task.task_key, project=task.project, workflow_id=run.workflow_id)
    return run


async def start_ready(state: State, project: str) -> list[NextStart]:
    """Call `start_next` until it starts nothing: fill the project's free slots. Never raises (callers are events)."""
    results: list[NextStart] = []
    try:
        while True:
            result = await start_next(state, project)
            results.append(result)
            if not result.started and not result.granted:
                return results
    except Exception:
        log.exception("start_next_failed", project=project)
        return results


async def start_all(state: State, skip: Collection[str] = ()) -> list[NextStart]:
    """`start_ready` for every registered project not in `skip` (the end of a sync pass, `fact scheduler on`)."""
    try:
        async with state.sessions() as session:
            projects = [ref.name for ref in await registered(session) if ref.name not in skip]
    except Exception:
        log.exception("start_next_failed")
        return []
    return [r for project in projects for r in await start_ready(state, project)]


async def run_ended(state: State, project: str, task_key: str) -> None:
    """Handle a run's end: hold its issue if it reached the failure cap, then fill the slot it freed."""
    try:
        async with state.sessions() as session:
            await hold_failure_capped(state.settings, session, project, task_key)
    except Exception:
        log.exception("task_hold_failed", task_key=task_key)
    await start_ready(state, project)


async def preview(state: State) -> SchedulerPreview:
    """Say what `start_next` would do, from the mirror and the runners' last heartbeats."""
    async with state.sessions() as session:
        ready = await ready_tasks(state.settings, session)
    requests, tasks = queue(ready)
    return SchedulerPreview(requests=requests, tasks=tasks, pools=ready.pools, projects=ready.projects)
