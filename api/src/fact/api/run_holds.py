"""
What holds a run going on, and which runs are paused (`runner-pools.md`, What a pause holds; `runs.md`, A paused run).

`run_hold` answers a run before its next step that needs the runner (`GET /runs/{id}/pool-hold`): what pauses its
runner pool for it (`fact.core.pool_choice.pause_for`: the pool's own pause, or those of every harness its next session
can use there), which holds every run but one a person started while the pool was already paused (`PoolPause.holds`), or its
project's daily budget, until 00:00 UTC or an admin's lift (`DaySpend.holds`, `fact.api.budgets`). A planning or
onboarding session never asks (`fact.sdk.pool_holds`). Held, the run gives its slot back and asks for one, which
`start_next` grants in the next of the project's pools that can take it (`fact.core.pool_choice.pick_for`).

`paused_runs` says which runs read Paused, why and until when: the one rule behind the runs list and its filter, the
run's page, a task's state and queue group, and the projects' counts. It decides only what is shown, from the slot
requests, the pauses, the budgets and the runners' heartbeats, never what `start_next` grants or what a run is
answered: a run asked before a step may go on where one asking for a slot waits, as when a pool has no runner.

A run kept to one pool (`runs.kept_pool`: a comparison's, or a person's on a task) waits for that one alone, through
any pause, and while no runner serves it.

A restart (an upgrade's, a lost run's) is the factory's start, so both hold it whenever it was created. Its start only
asks for its slot (`fact.api.run_start_rows`).
"""

import asyncio
from collections import defaultdict
from collections.abc import Collection, Sequence

from fact.api.capacity import connected
from fact.api.harness_pauses import effective as paused_harnesses
from fact.api.pool_loads import pool_loads
from fact.api.pool_pauses import effective_pauses
from fact.api.pools import Member, read_member, with_spend
from fact.api.projects import ref_of
from fact.api.run_counts import slot_requests
from fact.api.task_run_waits import waiting_runs
from fact.api.version_needs import run_needs, with_session
from fact.core.budget import DaySpend
from fact.core.enums import OPEN_RUN_STATUSES, RunStatus, StartedBy
from fact.core.harness_needs import SessionNeed
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run, Step
from fact.core.pool_choice import fits, pause_for, pauses_of, usable
from fact.core.pool_pause import NO_END, PauseCause, PoolPause, RunHold, RunHoldCause, RunPause
from fact.core.pools import DEFAULT_POOL, RunnerPoolSettings, find_pool, pool_owner
from fact.core.scheduler import PoolLoad, SlotRequest
from fact.core.settings import Settings
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession


def _held_by(pause: PoolPause, run: Run) -> bool:
    by_person = run.started_by == StartedBy.PERSON and run.kept_pool is None  # one kept to its pool waits for it
    return pause.holds(by_person=by_person, created_at=run.created_at)


async def _pause_hold(session: AsyncSession, member: Member, run: Run, harnesses: SessionNeed | None) -> RunHold | None:
    """
    Return the pause that holds `run`, or None when none does (no pause, or it is exempt).

    A run holding a slot is held by what pauses its own pool for its next session, which said its `harnesses` or needs
    nothing known. One waiting for a slot takes any pool of its project with its harnesses, or the one it keeps to, so
    it is held only when every such pool's pause holds it: by the one that ends first.
    """
    pools = list(member.pools)
    if run.pool is not None and find_pool(pools, run.pool) is None:  # one its project no longer declares
        pools.append(RunnerPoolSettings(name=DEFAULT_POOL).model_copy(update={"name": run.pool}))
    names = [pool.name for pool in pools]
    if not await effective_pauses(pools, session) and not await paused_harnesses(session, names):
        return None
    loads = await pool_loads(session, pools)
    if run.holds_slot:
        able, needs = [load for load in loads if load.pool == run.pool], with_session((), harnesses)
    else:
        needs = await run_needs(session, run, harnesses)
        declared = [load for load in loads if find_pool(member.pools, load.pool) is not None]
        able = [load for load in usable(declared, built_in=run.built_in, kept=run.kept_pool) if fits(load, needs)]
    pauses = [pause_for(load, needs, kept=run.kept_pool is not None) for load in able]
    holding = [pause for pause in pauses if pause is not None and _held_by(pause, run)]
    return RunHold.of(_first_to_end(holding)) if holding and len(holding) == len(able) else None


def _first_to_end(pauses: Sequence[PoolPause]) -> PoolPause:
    return min(pauses, key=lambda pause: pause.paused_until or NO_END)


def budget_holds(spend: DaySpend | None, member: Member, run: Run) -> RunHold | None:
    """Return the project's budget's hold on `run`, or None when it holds nothing (none reached, lifted, or exempt)."""
    if spend is None:
        return None
    if not spend.holds(by_person=run.started_by == StartedBy.PERSON, created_at=run.created_at):
        return None
    detail = spend.detail(member.project)
    pool = run.pool or (member.pools[0].name if member.pools else "")
    return RunHold(pool=pool, paused_until=spend.resets_at, detail=detail, held_by=RunHoldCause.DAILY_BUDGET)


async def run_hold(
    settings: Settings, session: AsyncSession, run: Run, harnesses: SessionNeed | None = None
) -> RunHold | None:
    """
    Return what holds `run` before its next step that needs the runner; None when it may go on, or it ended.

    `harnesses`: those the step's session can use, when it runs one and said.
    """
    if run.status == RunStatus.FINISHED:
        return None
    project = await session.get(Project, run.project_id)
    if project is None:
        return None
    (member,) = await with_spend(session, [await read_member(settings, ref_of(project))])
    return await _pause_hold(session, member, run, harnesses) or budget_holds(member.spend, member, run)


def _asking_pause(request: SlotRequest, member: Member, loads: Sequence[PoolLoad]) -> RunPause | None:
    """
    Return what paused a run asking for a slot: None while a pool it may take can give one, now or once one is free.

    A pool with no runner can give none, so it never hides another's pause, which is then the cause: the one that ends
    first. With no pool paused, the budget is, then that no runner is connected.
    """
    allowed = usable(loads, built_in=request.built_in, kept=request.kept_pool)
    found = pauses_of(allowed, request.needs, request.held_by, kept=request.kept_pool is not None)
    if found.pauses and not found.can_give:
        return RunPause.of(_first_to_end(found.pauses))
    if member.spend is not None and member.budget_holds(request):
        return RunPause(cause=PauseCause.DAILY_BUDGET, until=member.spend.resets_at)
    # no pool has its harness, or its project's pools are not known: it waits for those, not for a runner
    known = any(fits(p, request.needs) for p in allowed) or (request.kept_pool is not None and not allowed)
    return RunPause(cause=PauseCause.NO_RUNNER) if known and not found.can_give else None


async def _gone_machines(session: AsyncSession, where: Sequence[ColumnElement[bool]]) -> dict[str, RunPause]:
    """
    Return, by run id, the open runs holding a slot whose workspace's machine has no connected runner on their pool.

    The machine is the one of the run's latest step that has one. A run granted a slot again is prepared on any machine
    of the pool before a step says which: the runner that lists it among its runs has it.
    """
    moment = func.coalesce(Step.started_at, Step.queued_at)
    rank = func.row_number().over(partition_by=Step.run_id, order_by=(moment.desc(), Step.attempt.desc(), Step.id))
    steps = (
        select(Step.run_id, Step.machine_id, Step.pool, Run.pool.label("run_pool"), rank.label("place"))
        .join(Run, Run.id == Step.run_id)
        .where(Run.status.in_(OPEN_RUN_STATUSES), Run.holds_slot.is_(True), Step.machine_id.is_not(None), *where)
        .subquery()
    )
    latest = select(steps.c.run_id, steps.c.run_pool, steps.c.machine_id)
    rows = (await session.execute(latest.where(steps.c.place == 1, steps.c.pool == steps.c.run_pool))).all()
    if not rows:
        return {}
    runners = await connected(session, utcnow(), sorted({pool for _, pool, _ in rows}))
    return {
        run_id: RunPause(cause=PauseCause.RUNNER_DISCONNECTED, pool=pool, machine_id=machine)
        for run_id, pool, machine in rows
        if not any(r.machine_id == machine or run_id in r.runs for r in runners.get(pool, []))
    }


async def _members(settings: Settings, session: AsyncSession, projects: Collection[str]) -> dict[str, Member]:
    rows = await session.scalars(select(Project).where(Project.name.in_(sorted(projects))))
    found = await asyncio.gather(*(read_member(settings, ref_of(project)) for project in rows.all()))
    return {m.project: m for m in await with_spend(session, list(found))}


async def paused_runs(settings: Settings, session: AsyncSession, *where: ColumnElement[bool]) -> dict[str, RunPause]:
    """
    Return what paused each paused run matching `where` (conditions on `Run`), by run id (`runs.md`, A paused run).

    A run is paused when it asks for a slot no pool it may take can give, or holds one on a machine that is gone, and
    waits on no person, review or CI. It reads the open runs that ask for a slot or hold one, never the others.
    """
    requests = {r.run_id: r for r in await slot_requests(session, where=where)}
    gone = await _gone_machines(session, where)
    if not requests and not gone:
        return {}
    projects = {r.project for r in requests.values()} | {pool_owner(p.pool) for p in gone.values() if p.pool}
    members = await _members(settings, session, projects)
    # a `github` pool's machine is its run's own job, which sends no heartbeat
    jobs = {pool.name for m in members.values() for pool in m.pools if pool.runner_workflow is not None}
    found = {run_id: pause for run_id, pause in gone.items() if pause.pool not in jobs}
    asking = [p for name in {r.project for r in requests.values()} if name in members for p in members[name].pools]
    loads: dict[str, list[PoolLoad]] = defaultdict(list)
    for load in await pool_loads(session, asking) if asking else []:
        loads[load.project].append(load)
    for run_id, request in requests.items():
        member = members.get(request.project)
        if member is not None and (pause := _asking_pause(request, member, loads[request.project])) is not None:
            found[run_id] = pause
    waiting = await waiting_runs(session, list(found))
    return {run_id: pause for run_id, pause in found.items() if run_id not in waiting}
