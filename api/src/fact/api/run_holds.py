"""
What holds a run going on: its runner pool's pause (`runner-pools.md`, What a pause holds).

A pause holds every run of its pool at its next step that needs the runner, but one a person started while the pool was
already paused (`PoolPause.holds`); a planning or onboarding session never asks (`fact.sdk.pool_holds`). `run_hold`
answers a run before such a step (`GET /runs/{id}/pool-hold`); `unheld_requests` keeps `start_next` from granting a slot to a
run the pause holds, so it waits until the pause ends and is then served before any new task; `waiting_holds` tells
the runs list (`with_holds`) and the run's page which runs wait on a pause, and until when.
"""

from collections.abc import Collection, Sequence

from fact.api.pool_pauses import effective_pauses, now, stored
from fact.api.pools import read_member
from fact.api.projects import ref_of
from fact.api.run_counts import slot_requests
from fact.api.run_schemas import RunRow
from fact.core.enums import RunStatus, StartedBy
from fact.core.models import Project, Run
from fact.core.pool_pause import PoolPause, RunHold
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


async def project_pauses(
    settings: Settings, session: AsyncSession, project_ids: Collection[int]
) -> dict[int, PoolPause]:
    """Return the pause holding the pool each project's runs use now, by project id; a project nothing holds is not in it."""
    at = now()
    active = {p.pool: p for p in await stored(session) if p.active(at)}
    if not active or not project_ids:
        return {}
    found: dict[int, PoolPause] = {}
    for project in await session.scalars(select(Project).where(Project.id.in_(project_ids))):
        pause = active.get((await read_member(settings, ref_of(project))).pool)
        if pause is not None:
            found[project.id] = pause
    return found


async def run_hold(settings: Settings, session: AsyncSession, run: Run) -> RunHold | None:
    """Return what holds `run` before its next step that needs the runner; None when it may go on."""
    return holds((await project_pauses(settings, session, [run.project_id])).get(run.project_id), run)


async def waiting_holds(settings: Settings, session: AsyncSession, runs: Sequence[Run]) -> dict[str, RunHold]:
    """Return, by run id, the hold on each run of `runs` that waits on its pool's pause: open and asking for a slot."""
    waiting = [r for r in runs if r.wants_slot_at is not None and not r.holds_slot and r.status != RunStatus.FINISHED]
    if not waiting:
        return {}
    pauses = await project_pauses(settings, session, {r.project_id for r in waiting})
    found = {r.id: holds(pauses.get(r.project_id), r) for r in waiting}
    return {run_id: hold for run_id, hold in found.items() if hold is not None}


async def unheld(session: AsyncSession, pause: PoolPause | None, requests: list[SlotRequest]) -> list[SlotRequest]:
    """Return the `requests` the pool's `pause` does not hold, in their order: all of them without a pause."""
    if pause is None or not requests:
        return requests
    query = select(Run).where(Run.id.in_([r.run_id for r in requests]))
    held = {run.id for run in await session.scalars(query) if holds(pause, run) is not None}
    return [r for r in requests if r.run_id not in held]


async def unheld_requests(session: AsyncSession, pool: RunnerPoolSettings, projects: list[str]) -> list[SlotRequest]:
    """Return the runs of `projects` asking for a slot of `pool` that its pause does not hold, oldest first."""
    requests = await slot_requests(session, projects)
    return await unheld(session, (await effective_pauses([pool], session)).get(pool.name), requests)


async def with_holds(settings: Settings, session: AsyncSession, rows: list[RunRow]) -> list[RunRow]:
    """Return the runs list's `rows` with the hold on each run waiting on its pool's pause (`pool_hold`)."""
    open_ids = [r.id for r in rows if r.status != RunStatus.FINISHED]
    if not open_ids:
        return rows
    runs = list(await session.scalars(select(Run).where(Run.id.in_(open_ids))))
    found = await waiting_holds(settings, session, runs)
    return [r.model_copy(update={"pool_hold": found[r.id]}) if r.id in found else r for r in rows]
