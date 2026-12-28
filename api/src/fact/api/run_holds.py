"""
What holds a run going on: its runner pool's pause (`runner-pools.md`, What a pause holds), or its project's budget.

A pause holds every run on its pool at its next step that needs the runner, but one a person started while the pool was
already paused (`PoolPause.holds`); a planning or onboarding session never asks (`fact.sdk.pool_holds`). Held, the run
gives its slot back and asks for one, which `start_next` grants in the next of the project's pools that can take it
(`fact.core.pool_choice.pick_for`): only while every pool's pause holds it does it wait on a pause. A project that
spent its daily budget is held by the same rule, on every pool, until 00:00 UTC or an admin's lift: every run of it
but one a person started once the budget was reached (`DaySpend.holds`, `fact.api.budgets`). `run_hold` answers a run
before such a step (`GET /runs/{id}/pool-hold`); `waiting_holds` tells the runs list (`with_holds`) and the run's page
which runs wait on a hold, and until when.

A run kept to one pool (`runs.kept_pool`: a comparison's, or a person's on a task) waits for that one alone, through
any pause, and while no runner serves it.

A restart (an upgrade's, a lost run's) is the factory's start, so both hold it whenever it was created. Its start only
asks for its slot (`fact.api.run_start_rows`).
"""

from collections.abc import Collection, Sequence
from dataclasses import replace

from fact.api.budgets import held_spends
from fact.api.pool_loads import pool_loads
from fact.api.pool_pauses import now, stored
from fact.api.pools import Member, read_member
from fact.api.projects import ref_of
from fact.api.run_schemas import RunRow
from fact.core.budget import DaySpend
from fact.core.enums import RunStatus, StartedBy
from fact.core.models import Project, Run
from fact.core.pool_choice import serves, undeclared_pool
from fact.core.pool_pause import NO_END, PoolPause, RunHold, RunHoldCause
from fact.core.settings import Settings
from sqlalchemy import select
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


def hold_of(pauses: dict[str, PoolPause], member: Member | None, run: Run) -> RunHold | None:
    """Return what holds `run`: a pause first, then its project's budget; None when neither does."""
    if member is None:
        return None
    return pause_holds(pauses, member, run) or budget_holds(member.spend, member, run)


async def _kept_holds(session: AsyncSession, member: Member, runs: Sequence[Run]) -> dict[str, RunHold]:
    """Return, by run id, the hold on each of the project's `runs` whose one pool has no runner, or is gone."""
    kept = [run for run in runs if run.kept_pool is not None]
    loads = {load.pool: load for load in await pool_loads(session, member.pools)} if kept else {}
    found: dict[str, RunHold] = {}
    for run in kept:
        key = run.kept_pool or ""
        if key not in loads:
            detail = undeclared_pool(key)
        elif not serves(loads[key]):
            detail = f"no runner is connected to pool {key}, which the run keeps to"
        else:
            continue
        found[run.id] = RunHold(pool=key, paused_until=None, detail=detail, held_by=RunHoldCause.NO_RUNNER)
    return found


async def project_holds(
    settings: Settings, session: AsyncSession, project_ids: Collection[int]
) -> tuple[dict[str, PoolPause], dict[int, Member]]:
    """Return the pauses that hold now, by pool key, and, by id, each project with its pools and its spend."""
    at = now()
    active = {p.pool: p for p in await stored(session) if p.active(at)}
    found: dict[int, Member] = {}
    for project in await session.scalars(select(Project).where(Project.id.in_(project_ids))):
        found[project.id] = await read_member(settings, ref_of(project))
    spent = await held_spends(session, {m.project: m.budget_usd for m in found.values()})
    return active, {pid: replace(m, spend=spent.get(m.project)) for pid, m in found.items()}


async def run_hold(settings: Settings, session: AsyncSession, run: Run) -> RunHold | None:
    """Return what holds `run` before its next step that needs the runner; None when it may go on."""
    pauses, members = await project_holds(settings, session, [run.project_id])
    return hold_of(pauses, members.get(run.project_id), run)


async def waiting_holds(settings: Settings, session: AsyncSession, runs: Sequence[Run]) -> dict[str, RunHold]:
    """Return, by run id, the hold on each run of `runs` that waits on a hold: open and asking for a slot."""
    waiting = [r for r in runs if r.wants_slot_at is not None and not r.holds_slot and r.status != RunStatus.FINISHED]
    if not waiting:
        return {}
    pauses, members = await project_holds(settings, session, {r.project_id for r in waiting})
    holds = {r.id: hold_of(pauses, members.get(r.project_id), r) for r in waiting}
    found = {run_id: hold for run_id, hold in holds.items() if hold is not None}
    for project_id, member in members.items():
        free = [r for r in waiting if r.project_id == project_id and r.id not in found]
        found |= await _kept_holds(session, member, free)
    return found


async def with_holds(settings: Settings, session: AsyncSession, rows: list[RunRow]) -> list[RunRow]:
    """Return the runs list's `rows` with the hold on each run waiting on one (`pool_hold`)."""
    open_ids = [r.id for r in rows if r.status != RunStatus.FINISHED]
    if not open_ids:
        return rows
    runs = list(await session.scalars(select(Run).where(Run.id.in_(open_ids))))
    found = await waiting_holds(settings, session, runs)
    return [r.model_copy(update={"pool_hold": found[r.id]}) if r.id in found else r for r in rows]
