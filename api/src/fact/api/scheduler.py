"""
`start_next(pool)`: start the pool's next task from the task mirror. Nothing ticks: it runs on events.

A pool is a project's runner pool (each project has its own, `runner_pool.max_concurrent_runs`). `start_next`:

1. starts nothing while the scheduler is off (dev only, `fact.api.scheduler_switch`), unless `ignore_switch`
   (`POST /scheduler/run-next`);
2. takes the pool's database lease (`fact.api.pool_lock`: a lease row on SQLite, an advisory lock on Postgres); a call
   that finds it held returns at once and the holder runs once more for it; the holder renews the lease before each
   re-read and start;
3. starts nothing while its project is paused (`projects.paused`; runs already going continue), while the pool is at
   its cap, or when no candidate is ready (`fact.api.candidates`);
4. asks the usage gate (`UsageGate`), only now that a task would start;
5. re-reads each candidate in turn (an issue is hydrated into the mirror, then checked there again; a file task is read
   again by the start itself) and starts the first still valid through `start_task` (`POST /runs/start` with
   `scheduled: true`), which refuses (409) one closed, held or taken since: it goes on with the next.

It starts at most one task; `start_ready` calls it until it starts nothing. Callers (`start_ready`): a run ending
(`run_ended`, which first holds an issue that reached the failure cap), a hydrate that changed a task, the end of each
task sync pass (`start_all`), `fact scheduler on`, and `fact scheduler run-next` (one `start_next` per pool).

`preview` is `fact scheduler status`: the same candidates in start order with why each waits, judged on the usage
gate's last answer; it never calls GitHub nor the usage endpoint.
"""

from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from fact.api.candidates import Pool, candidates, read_pool, ready_tasks, still_ready
from fact.api.failure_cap import hold_failure_capped
from fact.api.mirror.hydrate import hydrate
from fact.api.mirror.repos import synced_repos
from fact.api.pool_lock import Lease, pool_lease
from fact.api.projects import is_paused, lookup, registry
from fact.api.routers.run_start import RunStart, RunStarted, start_task
from fact.api.run_counts import active_by_project
from fact.api.scheduler_switch import is_on
from fact.api.usage_gate import UsageGate
from fact.core.github import GitHubAppConfigError, GitHubError
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.scheduler import PlannedTask, ProjectLoad, ReadyTask, plan
from fact.core.settings import ProjectRef, Settings
from fact.core.tasks import is_issue
from fact.core.usage_gate import GateState, UsageCheck
from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from starlette.datastructures import State

log = get_logger(__name__)

OFF = "the scheduler is off"
BUSY = "another start_next holds the pool: it runs again for this call"
PAUSED = "the project is paused"
LEASE_LOST = "the pool's lease expired and another start_next took it"


@dataclass
class SchedulerRuntime:
    """The scheduler's state in this process (`app.state.scheduler`): the usage gate's last answer, nothing else."""

    gate: UsageGate


class Skipped(BaseModel):
    task_key: str
    reason: str  # why the re-read or the start refused it


class NextStart(BaseModel):
    """What one `start_next` did for a pool: the run it started, the candidates it passed over, or why nothing."""

    pool: str
    started: list[RunStarted] = Field(default_factory=list)
    skipped: list[Skipped] = Field(default_factory=list)
    reason: str = ""  # why nothing (more) started: off, busy, cap, usage, nothing ready


class SchedulerPreview(BaseModel):
    tasks: list[PlannedTask] = Field(default_factory=list)  # in the order `start_next` would start them
    usage: UsageCheck | None = None  # the usage gate's last answer (any process's); None before the first
    projects: list[ProjectLoad] = Field(default_factory=list)  # each project's active runs against its pool's cap


async def start_next(state: State, pool: str, *, ignore_switch: bool = False) -> NextStart:
    """Start the pool's next ready task, if its cap, the usage gate and a re-read allow one."""
    ref = await lookup(state.sessions, pool)
    if ref is None:
        return NextStart(pool=pool, reason=f"no project {pool}")
    if not ignore_switch and state.settings.is_dev_environment():
        async with state.sessions() as session:
            if not await is_on(session):
                return NextStart(pool=pool, reason=OFF)
    lease = pool_lease(state.sessions, pool)
    if not await lease.acquire():
        return NextStart(pool=pool, reason=BUSY)
    try:
        result = await _next(state, await _pool(state, ref), lease)
        while not await lease.release():  # a call came meanwhile: do its work too
            more = await _next(state, await _pool(state, ref), lease)
            result = result.model_copy(
                update={"started": [*result.started, *more.started], "skipped": [*result.skipped, *more.skipped]}
            )
    except BaseException:
        await lease.drop()
        raise
    return result


async def _pool(state: State, ref: ProjectRef) -> Pool:
    async with state.sessions() as session:
        paused = await is_paused(session, ref.name)
    return await read_pool(state.settings, ref, paused=paused)


async def _next(state: State, pool: Pool, lease: Lease) -> NextStart:
    settings: Settings = state.settings
    if pool.paused:
        return NextStart(pool=pool.project, reason=PAUSED)
    async with state.sessions() as session:
        active = (await active_by_project(session)).get(pool.project, 0)
        if active >= pool.max_concurrent_runs:
            return NextStart(pool=pool.project, reason=f"max_concurrent_runs {pool.max_concurrent_runs} reached")
        found = await candidates(settings, session, pool)
    if not found:
        return NextStart(pool=pool.project, reason="nothing ready")
    if reason := await _usage_full(state.scheduler.gate):
        return NextStart(pool=pool.project, reason=f"usage full: {reason}")
    return await _first_valid(state, pool, found, lease)


async def _first_valid(state: State, pool: Pool, found: list[ReadyTask], lease: Lease) -> NextStart:
    """Re-read the candidates in turn and start the first still valid, renewing the lease before each step."""
    skipped: list[Skipped] = []
    for task in found:
        if not await lease.renew():  # it outran the lease and another call holds the pool now: leave the start to it
            return NextStart(pool=pool.project, skipped=skipped, reason=LEASE_LOST)
        if why := await _reread(state, pool, task):
            skipped.append(Skipped(task_key=task.task_key, reason=why))
            continue
        if not await lease.renew():
            return NextStart(pool=pool.project, skipped=skipped, reason=LEASE_LOST)
        started = await _start(state, task, skipped)
        if started is not None:
            return NextStart(pool=pool.project, started=[started], skipped=skipped)
    return NextStart(pool=pool.project, skipped=skipped, reason="no candidate was still ready")


async def _reread(state: State, pool: Pool, task: ReadyTask) -> str:
    """Hydrate an issue into the mirror and check it there again; "" when it may start (a file task: the start reads it)."""
    if not is_issue(task.task_key):
        return ""
    settings: Settings = state.settings
    try:
        app, synced = github_app.shared_app(settings), await synced_repos(settings, await registry(state.sessions))
        async with state.sessions() as session:
            await hydrate(session, app, synced, task.task_key)
            await session.commit()
            ok = await still_ready(settings, session, pool, task.task_key)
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
            if not result.started:
                return results
    except Exception:
        log.exception("start_next_failed", pool=pool)
        return results


async def start_all(state: State) -> list[NextStart]:
    """`start_ready` for every pool (the end of a sync pass, `fact scheduler on`)."""
    return [r for ref in await registry(state.sessions) for r in await start_ready(state, ref.name)]


async def run_ended(state: State, project: str, task_key: str) -> None:
    """Handle a run's end: hold its issue if it reached the failure cap, then fill its pool's freed slot."""
    try:
        async with state.sessions() as session:
            await hold_failure_capped(state.settings, session, project, task_key)
    except Exception:
        log.exception("task_hold_failed", task_key=task_key)
    await start_ready(state, project)


async def preview(state: State, now: datetime | None = None) -> SchedulerPreview:
    """Say what `start_next` would do, from the mirror, judged on the usage gate's last answer (never a new call)."""
    async with state.sessions() as session:
        ready = await ready_tasks(state.settings, session)
    usage: UsageCheck | None = await state.scheduler.gate.latest()
    held = usage is not None and usage.held(now or datetime.now(UTC))
    return SchedulerPreview(
        tasks=plan(ready, usage.reason if held and usage else ""), usage=usage, projects=ready.projects
    )


async def _usage_full(gate: UsageGate) -> str:
    """Why a full usage window holds every start; "" to start (unreadable usage is an error, not a block)."""
    try:
        check = await gate.check(datetime.now(UTC))
    except Exception:
        log.exception("usage_gate_failed")
        return ""
    if check.state == GateState.UNAVAILABLE:
        log.error("claude_usage_unavailable", error=check.error)
    elif check.state == GateState.FULL:
        log.info("claude_usage_full", windows=check.reason, next_call_at=check.next_call_at)
        return check.reason
    return ""
