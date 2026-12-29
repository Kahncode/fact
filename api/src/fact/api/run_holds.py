"""
What holds a run going on, and which runs are paused (`runner-pools.md`, What a pause holds; `runs.md`, A paused run).

`run_hold` answers a run before its next step that needs the runner (`GET /runs/{id}/pool-hold`): its runner pool's
pause, which holds every run but one a person started while the pool was already paused (`PoolPause.holds`), or its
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
from fact.api.pool_loads import pool_loads
from fact.api.pool_pauses import now, stored
from fact.api.pools import Member, read_member, with_spend
from fact.api.projects import ref_of
from fact.api.run_counts import slot_requests
from fact.api.task_run_waits import waiting_runs
from fact.core.budget import DaySpend
from fact.core.enums import OPEN_RUN_STATUSES, RunStatus, StartedBy
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run, Step
from fact.core.pool_choice import fits, serves, usable
from fact.core.pool_pause import NO_END, PauseCause, PoolPause, RunHold, RunHoldCause, RunPause
from fact.core.pools import pool_owner
from fact.core.scheduler import PoolLoad, SlotRequest
from fact.core.settings import Settings
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession


def _held_by(pause: PoolPause, run: Run) -> bool:
    by_person = run.started_by == StartedBy.PERSON and run.kept_pool is None  # one kept to its pool waits for it
    return pause.holds(by_person=by_person, created_at=run.created_at)


def pause_holds(pauses: dict[str, PoolPause], member: Member, run: Run) -> RunHold | None:
    """
    Return the pause that holds `run`, or None when none does (no pause, the run ended, or it is exempt).

    A run holding a slot is held by its own pool's pause. One waiting for a slot takes any pool of its project, or the
    one it keeps to, so it is held only when every such pool's pause holds it: by the one that ends first.
    """
    if run.status == RunStatus.FINISHED:
        return None
    if run.holds_slot:
        pause = pauses.get(run.pool or "")
        return RunHold.of(pause) if pause is not None and _held_by(pause, run) else None
    able = [p.name for p in member.pools if not (run.built_in and p.runner_workflow is not None)]
    pools = [name for name in able if run.kept_pool in {None, name}]
    holding = [p for name in pools if (p := pauses.get(name)) is not None and _held_by(p, run)]
    if not pools or len(holding) < len(pools):
        return None
    return RunHold.of(min(holding, key=lambda p: p.paused_until or NO_END))


def budget_holds(spend: DaySpend | None, member: Member, run: Run) -> RunHold | None:
    """Return the project's budget's hold on `run`, or None when it holds nothing (none reached, lifted, or exempt)."""
    if spend is None or run.status == RunStatus.FINISHED:
        return None
    if not spend.holds(by_person=run.started_by == StartedBy.PERSON, created_at=run.created_at):
        return None
    detail = spend.detail(member.project)
    pool = run.pool or (member.pools[0].name if member.pools else "")
    return RunHold(pool=pool, paused_until=spend.resets_at, detail=detail, held_by=RunHoldCause.DAILY_BUDGET)


async def run_hold(settings: Settings, session: AsyncSession, run: Run) -> RunHold | None:
    """Return what holds `run` before its next step that needs the runner; None when it may go on."""
    project = await session.get(Project, run.project_id)
    if project is None:
        return None
    (member,) = await with_spend(session, [await read_member(settings, ref_of(project))])
    at = now()
    pauses = {p.pool: p for p in await stored(session) if p.active(at)}
    return pause_holds(pauses, member, run) or budget_holds(member.spend, member, run)


def _asking_pause(request: SlotRequest, member: Member, loads: Sequence[PoolLoad]) -> RunPause | None:
    """
    Return what paused a run asking for a slot: None while a pool it may take can give one, now or once one is free.

    A pool with no runner can give none, so it never hides another's pause, which is then the cause: the one that ends
    first. With no pool paused, the budget is, then that no runner is connected.
    """
    allowed = usable(loads, built_in=request.built_in, kept=request.kept_pool)
    pools = [p for p in allowed if fits(p, request.needs)]
    holding = [p.pause for p in pools if p.pause is not None and request.held_by(p.pause)]
    can_give = [p for p in pools if serves(p) and (p.pause is None or not request.held_by(p.pause))]
    if holding and not can_give:
        return RunPause.of(min(holding, key=lambda pause: pause.paused_until or NO_END))
    asked = request.created_at or request.asked_at
    if member.spend is not None and member.spend.holds(by_person=request.by_person, created_at=asked):
        return RunPause(cause=PauseCause.DAILY_BUDGET, until=member.spend.resets_at)
    # no pool has its harness, or its project's pools are not known: it waits for those, not for a runner
    known = bool(pools) or (request.kept_pool is not None and not allowed)
    return RunPause(cause=PauseCause.NO_RUNNER) if known and not can_give else None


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
