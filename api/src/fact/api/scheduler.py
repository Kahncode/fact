"""
`start_next(pool)`: start the pool's next task from the task mirror. Nothing ticks: it runs on events.

A pool is keyed `<project>/<pool>`: one project's own, declared in its `.fact/project.yaml`, or the factory's, which
serves the factory project alone (`fact.api.pools`); its `max_concurrent_runs` counts its project's runs holding a slot,
on every machine of the pool. `start_next`:

1. takes the pool's database lease (`fact.api.pool_lock`: a lease row on SQLite, an advisory lock on Postgres); a call
   that finds it held returns at once and the holder runs once more for it; the holder renews the lease before each
   re-read and start;
2. grants nothing while the factory is halted or upgrading (`fact.api.upgrade_hold`) or the pool is at its cap (the
   runs holding a slot, `fact.api.slots`); else grants a slot (the `slot_granted` signal) to the pool's oldest run
   asking for one no hold holds (its pause, its project's budget: `fact.api.run_holds`), as runs already going go
   before new work, even while the scheduler is off: once a hold ends, the runs it held go first;
3. starts no new task while the scheduler is off (dev only, `fact.api.scheduler_switch`), unless `ignore_switch`
   (`POST /scheduler/run-next`);
4. starts nothing while every project of the pool is paused (`projects.paused`; runs already going continue);
5. starts nothing while the pool is paused (`fact.api.pool_pauses`): the hold `pool_paused`, with who set it and until
   when, before any candidate is read;
6. starts nothing while the pool's connected runners advertise no free slot (`fact.api.capacity`: none connected, or
   every free slot taken since their last heartbeat), or when no candidate is ready (`fact.api.candidates`: the
   project with the fewest active runs in the pool first, then each project's own order); with no candidate and no run
   asking for a slot, it starts a background run instead: a scoring run (`fact.api.scoring_starts`), else a
   benchmark run of an open fill (`fact.api.benchmark_starts`);
7. re-reads each candidate in turn (an issue is hydrated into the mirror, then checked there again; an internal task
   is read again by the start itself) and starts the first still valid through `start_task` (`POST /runs` with
   `scheduled: true`), which refuses (409) one closed, held or taken since: it goes on with the next. A start takes
   one of the free slots a runner advertised (`capacity.take`) until that runner's next heartbeat.

It grants or starts at most one; `start_ready` calls it until it does neither. Callers (`start_ready`): a run ending
(`run_ended`, which first holds an issue that reached the failure cap), a hydrate that changed a task, a runner whose
heartbeat brought its pool's capacity back (`PUT /runner/heartbeat`), a person clearing a pool's pause (`DELETE
/pools/{project}/{pool}/pause`), the end of each task sync pass (`start_all`, which also catches a pause that ended),
`fact scheduler on`, and `fact scheduler run-next` (one `start_next` per pool). A caller
that knows a project calls `start_project_pool`, which fills the pool that project names.

`preview` is `fact scheduler status`: the same candidates in start order with why each waits, with each pool's
connected runners; it never calls GitHub.
"""

from datetime import UTC, datetime

import httpx
from fact.api import capacity, run_holds, upgrade_hold
from fact.api.benchmark_starts import start_background
from fact.api.candidates import candidates, ready_tasks, still_ready
from fact.api.failure_cap import hold_failure_capped
from fact.api.mirror.hydrate import hydrate
from fact.api.mirror.repos import synced_repos
from fact.api.pool_lock import Lease, pool_lease
from fact.api.pools import Member, all_pools, counted, every_pool, in_pool, members, pool_held, read_member
from fact.api.projects import lookup, registered
from fact.api.routers.run_start import RunStart, RunStarted, start_task
from fact.api.run_counts import active_by_project, held_by_project
from fact.api.scheduler_switch import is_on
from fact.api.slots import grant
from fact.core.github import GitHubAppConfigError, GitHubError
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.pools import RunnerPoolSettings, find_pool
from fact.core.scheduler import (
    Hold,
    PlannedRequest,
    PlannedTask,
    PoolLoad,
    ProjectLoad,
    ReadyTask,
    SlotRequest,
    queue,
)
from fact.core.settings import Settings
from fact.core.tasks import is_issue
from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from starlette.datastructures import State

log = get_logger(__name__)

OFF = "the scheduler is off"
BUSY = "another start_next holds the pool: it runs again for this call"
PAUSED = "every project of the pool is paused"
LEASE_LOST = "the pool's lease expired and another start_next took it"


class Skipped(BaseModel):
    task_key: str
    reason: str  # why the re-read or the start refused it (or the grant, for a run asking for a slot)


class NextStart(BaseModel):
    """What one `start_next` did for a pool: the run it started, the candidates it passed over, or why nothing."""

    pool: str
    started: list[RunStarted] = Field(default_factory=list)
    granted: list[str] = Field(default_factory=list)  # the run given a slot it asked for, before any new task
    skipped: list[Skipped] = Field(default_factory=list)
    reason: str = ""  # why nothing (more) started: off, busy, cap, the pool paused, no runner capacity, nothing ready
    hold: Hold | None = None  # `pool_paused` when the pool's pause held it (`reason` says who set it, until when)


class SchedulerPreview(BaseModel):
    # the runs asking for a slot, oldest first: `start_next` grants them before it starts any task
    requests: list[PlannedRequest] = Field(default_factory=list)
    tasks: list[PlannedTask] = Field(default_factory=list)  # in the order `start_next` would start them
    # each runner pool's cap, the active runs of its projects and its connected runners (`hold`: why they take none)
    pools: list[PoolLoad] = Field(default_factory=list)
    projects: list[ProjectLoad] = Field(default_factory=list)  # each project's pool and active runs


async def start_next(state: State, pool: str, *, ignore_switch: bool = False) -> NextStart:
    """Start the next ready task of the pool (by key), if its cap, its runners' free slots and a re-read allow one."""
    async with state.sessions() as session:
        defined = find_pool(await all_pools(state.settings, session), pool)
        held = await upgrade_hold.factory_hold(session)
    if held is not None:  # the kill switch or a breaking upgrade: no task starts and no slot is granted
        return NextStart(pool=pool, reason=held[1], hold=held[0])
    if defined is None:
        return NextStart(pool=pool, reason=f"no runner pool {pool}: neither the factory nor its project declares it")
    lease = pool_lease(state.sessions, pool)
    if not await lease.acquire():
        return NextStart(pool=pool, reason=BUSY)
    try:
        result = await _next(state, defined, lease, ignore_switch=ignore_switch)
        while not await lease.release():  # a call came meanwhile: do its work too
            more = await _next(state, defined, lease, ignore_switch=ignore_switch)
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


async def _next(state: State, pool: RunnerPoolSettings, lease: Lease, *, ignore_switch: bool) -> NextStart:
    settings: Settings = state.settings
    async with state.sessions() as session:
        found_members = await members(settings, session)
        on = in_pool(found_members, pool.name)
        held = await held_by_project(session)
        if sum(held.get(m.project, 0) for m in counted(found_members, pool.name)) >= pool.max_concurrent_runs:
            return NextStart(pool=pool.name, reason=f"max_concurrent_runs {pool.max_concurrent_runs} reached")
        requests = await run_holds.unheld_requests(session, pool, on)
    skipped: list[Skipped] = []
    if requests and (granted := await _grant_first(state, pool.name, requests, lease, skipped)) is not None:
        return granted
    if reason := await _no_new_task(state, on, ignore_switch=ignore_switch):
        return NextStart(pool=pool.name, skipped=skipped, reason=reason)
    async with state.sessions() as session:
        if held_by := await pool_held(session, pool):
            return NextStart(pool=pool.name, skipped=skipped, reason=held_by[0], hold=held_by[1])
        found = await candidates(settings, session, on, await active_by_project(session))
    if not found:  # nothing waits: a background run may take the slot, never while a run asks for one back
        background = [m.project for m in on if not (m.paused or m.incompatible or m.over_budget)]
        if requests or (begun := await start_background(state, background)) is None:
            return NextStart(pool=pool.name, skipped=skipped, reason="nothing ready")
        started = NextStart(pool=pool.name, started=[begun], skipped=skipped)
    else:
        started = await _first_valid(state, pool.name, {m.project: m for m in on}, found, lease)
    if started.started:
        async with state.sessions() as session:
            await capacity.take(session, pool.name, datetime.now(UTC))
    return started.model_copy(update={"skipped": [*skipped, *started.skipped]})


async def _no_new_task(state: State, on: list[Member], *, ignore_switch: bool) -> str:
    """Why the pool starts no new task, whatever runs already going got: the switch off (dev only), or all paused."""
    if not ignore_switch and state.settings.is_dev_environment():
        async with state.sessions() as session:
            if not await is_on(session):
                return OFF
    return PAUSED if on and all(m.paused for m in on) else ""


async def _grant_first(
    state: State, pool: str, requests: list[SlotRequest], lease: Lease, skipped: list[Skipped]
) -> NextStart | None:
    """Grant a slot to the oldest run asking for one that takes it; None when none did (new tasks may start then)."""
    for request in requests:
        if not await lease.renew():
            return NextStart(pool=pool, skipped=skipped, reason=LEASE_LOST)
        if why := await grant(state, request, pool):
            skipped.append(Skipped(task_key=request.task_key, reason=f"run {request.run_id}: {why}"))
            continue
        return NextStart(pool=pool, granted=[request.run_id], skipped=skipped)
    return None


async def _first_valid(
    state: State, pool: str, on: dict[str, Member], found: list[ReadyTask], lease: Lease
) -> NextStart:
    """Re-read the candidates in turn and start the first still valid, renewing the lease before each step."""
    skipped: list[Skipped] = []
    for task in found:
        if not await lease.renew():  # it outran the lease and another call holds the pool now: leave the start to it
            return NextStart(pool=pool, skipped=skipped, reason=LEASE_LOST)
        if why := await _reread(state, on[task.project], task):
            skipped.append(Skipped(task_key=task.task_key, reason=why))
            continue
        if not await lease.renew():
            return NextStart(pool=pool, skipped=skipped, reason=LEASE_LOST)
        started = await _start(state, task, skipped)
        if started is not None:
            return NextStart(pool=pool, started=[started], skipped=skipped)
    return NextStart(pool=pool, skipped=skipped, reason="no candidate was still ready")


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
    except HTTPException as exc:  # refused (closed, held or taken since the read, or the cap filled), Temporal down
        log.warning("scheduled_start_refused", task_key=task.task_key, status=exc.status_code, detail=exc.detail)
        skipped.append(Skipped(task_key=task.task_key, reason=str(exc.detail)))
        return None
    except Exception as exc:
        log.exception("scheduled_start_failed", task_key=task.task_key, project=task.project)
        skipped.append(Skipped(task_key=task.task_key, reason=str(exc)))
        return None
    log.info("scheduled_run_started", task_key=task.task_key, project=task.project, workflow_id=run.workflow_id)
    return run


async def start_ready(state: State, pool: str) -> list[NextStart]:
    """Call `start_next` until it starts nothing: fill the pool's free slots. Never raises (callers are events)."""
    results: list[NextStart] = []
    try:
        while True:
            result = await start_next(state, pool)
            results.append(result)
            if not result.started and not result.granted:
                return results
    except Exception:
        log.exception("start_next_failed", pool=pool)
        return results


async def start_all(state: State) -> list[NextStart]:
    """`start_ready` for every pool (the end of a sync pass, `fact scheduler on`)."""
    try:
        pools = await every_pool(state.settings, state.sessions)
    except Exception:
        log.exception("start_next_failed")
        return []
    return [r for pool in pools for r in await start_ready(state, pool)]


async def start_project_pool(state: State, project: str) -> list[NextStart]:
    """`start_ready` for the pool `project` uses (a run of it ended, one of its tasks changed, it was resumed)."""
    try:
        ref = await lookup(state.sessions, project)
        if ref is None:
            return []
        pool = (await read_member(state.settings, ref)).pool
    except Exception:
        log.exception("start_next_failed", project=project)
        return []
    return await start_ready(state, pool)


async def run_ended(state: State, project: str, task_key: str) -> None:
    """Handle a run's end: hold its issue if it reached the failure cap, then fill its pool's freed slot."""
    try:
        async with state.sessions() as session:
            await hold_failure_capped(state.settings, session, project, task_key)
    except Exception:
        log.exception("task_hold_failed", task_key=task_key)
    await start_project_pool(state, project)


async def preview(state: State) -> SchedulerPreview:
    """Say what `start_next` would do, from the mirror and the runners' last heartbeats."""
    async with state.sessions() as session:
        ready = await ready_tasks(state.settings, session)
    requests, tasks = queue(ready)
    return SchedulerPreview(requests=requests, tasks=tasks, pools=ready.pools, projects=ready.projects)
