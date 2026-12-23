"""
What holds a run going on: its runner pool's pause (`runner-pools.md`, What a pause holds), or its project's budget.

A pause holds every run of its pool at its next step that needs the runner, but one a person started while the pool was
already paused (`PoolPause.holds`); a planning or onboarding session never asks (`fact.sdk.pool_holds`). A project that
spent its daily budget is held by the same rule, alone in its pool, until 00:00 UTC or an admin's lift: every run of it
but one a person started once the budget was reached (`DaySpend.holds`, `fact.api.budgets`). `run_hold` answers a run
before such a step (`GET /runs/{id}/pool-hold`); `unheld_requests` keeps `start_next` from granting a slot to a run
either holds, so it waits until the hold ends and is then served before any new task; `waiting_holds` tells the runs
list (`with_holds`) and the run's page which runs wait on a hold, and until when.

A restart (an upgrade's, a lost run's) is the factory's start, so both hold it whenever it was created. Its start only
asks for its slot (`fact.api.run_start_rows`), which `unheld_requests` leaves out while the pool has no runner capacity.
"""

from collections.abc import Collection, Sequence
from dataclasses import replace

from fact.api.budgets import held_spends
from fact.api.pool_pauses import effective_pauses, now, stored
from fact.api.pools import Member, no_capacity, read_member
from fact.api.projects import ref_of
from fact.api.run_counts import slot_requests
from fact.api.run_schemas import RunRow
from fact.core.budget import DaySpend
from fact.core.enums import RunStatus, StartedBy
from fact.core.models import Project, Run
from fact.core.pool_pause import PoolPause, RunHold, RunHoldCause
from fact.core.pools import RunnerPoolSettings
from fact.core.scheduler import SlotRequest
from fact.core.settings import Settings
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


def holds(pause: PoolPause | None, run: Run) -> RunHold | None:
    """Return the pause's hold on `run`, or None when it holds nothing (no pause, the run ended, or it is exempt)."""
    if pause is None or run.status == RunStatus.FINISHED:
        return None
    if not pause.holds(by_person=run.started_by == StartedBy.PERSON, created_at=run.created_at):
        return None
    return RunHold.of(pause)


def budget_holds(spend: DaySpend | None, member: Member, run: Run) -> RunHold | None:
    """Return the project's budget's hold on `run`, or None when it holds nothing (none reached, lifted, or exempt)."""
    if spend is None or run.status == RunStatus.FINISHED:
        return None
    if not spend.holds(by_person=run.started_by == StartedBy.PERSON, created_at=run.created_at):
        return None
    detail = spend.detail(member.project)
    return RunHold(pool=member.pool, paused_until=spend.resets_at, detail=detail, held_by=RunHoldCause.DAILY_BUDGET)


def hold_of(pause: PoolPause | None, member: Member | None, run: Run) -> RunHold | None:
    """Return what holds `run`: its pool's pause first, then its project's budget; None when neither does."""
    if (held := holds(pause, run)) is not None or member is None:
        return held
    return budget_holds(member.spend, member, run)


async def project_holds(
    settings: Settings, session: AsyncSession, project_ids: Collection[int]
) -> dict[int, tuple[PoolPause | None, Member]]:
    """Return, by project id, the pause holding the pool each project's runs use now and the project with its spend."""
    at = now()
    active = {p.pool: p for p in await stored(session) if p.active(at)}
    found: dict[int, Member] = {}
    for project in await session.scalars(select(Project).where(Project.id.in_(project_ids))):
        found[project.id] = await read_member(settings, ref_of(project))
    spent = await held_spends(session, {m.project: m.budget_usd for m in found.values()})
    return {pid: (active.get(m.pool), replace(m, spend=spent.get(m.project))) for pid, m in found.items()}


async def run_hold(settings: Settings, session: AsyncSession, run: Run) -> RunHold | None:
    """Return what holds `run` before its next step that needs the runner; None when it may go on."""
    pause, member = (await project_holds(settings, session, [run.project_id])).get(run.project_id, (None, None))
    return hold_of(pause, member, run)


async def waiting_holds(settings: Settings, session: AsyncSession, runs: Sequence[Run]) -> dict[str, RunHold]:
    """Return, by run id, the hold on each run of `runs` that waits on a hold: open and asking for a slot."""
    waiting = [r for r in runs if r.wants_slot_at is not None and not r.holds_slot and r.status != RunStatus.FINISHED]
    if not waiting:
        return {}
    found_holds = await project_holds(settings, session, {r.project_id for r in waiting})
    found = {r.id: hold_of(*found_holds.get(r.project_id, (None, None)), r) for r in waiting}
    return {run_id: hold for run_id, hold in found.items() if hold is not None}


async def unheld(
    session: AsyncSession, pause: PoolPause | None, on: Sequence[Member], requests: list[SlotRequest]
) -> list[SlotRequest]:
    """Return the `requests` neither the pool's `pause` nor their project's budget holds, in their order."""
    by_project = {m.project: m for m in on}
    if (pause is None and not any(m.over_budget for m in on)) or not requests:
        return requests
    query = select(Run).where(Run.id.in_([r.run_id for r in requests]))
    runs = {run.id: run for run in await session.scalars(query)}
    return [
        r for r in requests if r.run_id not in runs or hold_of(pause, by_project.get(r.project), runs[r.run_id]) is None
    ]


async def unheld_requests(session: AsyncSession, pool: RunnerPoolSettings, on: Sequence[Member]) -> list[SlotRequest]:
    """Return the runs of the projects `on` the pool asking for a slot that may take one under its cap, oldest first."""
    requests = await slot_requests(session, [m.project for m in on])
    free = await unheld(session, (await effective_pauses([pool], session)).get(pool.name), on, requests)
    if any(r.restart for r in free) and await no_capacity(session, pool):
        return [r for r in free if not r.restart]
    return free


async def with_holds(settings: Settings, session: AsyncSession, rows: list[RunRow]) -> list[RunRow]:
    """Return the runs list's `rows` with the hold on each run waiting on its pool's pause (`pool_hold`)."""
    open_ids = [r.id for r in rows if r.status != RunStatus.FINISHED]
    if not open_ids:
        return rows
    runs = list(await session.scalars(select(Run).where(Run.id.in_(open_ids))))
    found = await waiting_holds(settings, session, runs)
    return [r.model_copy(update={"pool_hold": found[r.id]}) if r.id in found else r for r in rows]
