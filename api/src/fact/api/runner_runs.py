"""
What a runner's heartbeat is answered of its pools: each one's pause, and where its runs stand (`fact runner status`).

A pool's runs are those on the runner's machine, as its heartbeat lists them, and those paused in the pool, which have
left their machine or whose machine is gone. A run is paused as `fact.api.run_holds.paused_runs` says and is at the
stage `fact.api.run_rows.current_stages` says, as in the runs list, so both read the same. A run paused in a pool is one
that holds or last held a slot there, else, with no pool yet (a restart), one that this pool's pause holds.

The ids come from the runner, so a run of a pool the heartbeat does not name is never answered. Only open runs are read.
"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Literal

from fact.api.pool_pauses import now
from fact.api.run_holds import paused_runs
from fact.api.run_rows import current_stages
from fact.core.enums import OPEN_RUN_STATUSES, RunStatus
from fact.core.models import Project, Run
from fact.core.pool_pause import PoolPause
from fact.core.pools import pool_owner
from fact.core.settings import Settings
from fact.core.tasks import short_key
from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession


class RunStanding(BaseModel):
    """Where an open run stands, as the runs list shows it."""

    id: str
    task: str  # its task's short key, `app#12`
    status: RunStatus | Literal["paused"]
    stage: str | None = None  # the label of the stage it is at; None while paused, or with no step yet


class PauseEnd(BaseModel):
    """A pool's pause that holds it now."""

    until: datetime | None  # None: no end, until a person resumes the pool


class PoolStanding(BaseModel):
    pool: str
    pause: PauseEnd | None = None  # None: the pool is not paused
    runs: list[RunStanding] = Field(default_factory=list)  # oldest first


async def pool_standings(
    settings: Settings, session: AsyncSession, stored: Sequence[PoolPause], on_machine: Mapping[str, Sequence[str]]
) -> list[PoolStanding]:
    """
    Return how each pool of `on_machine` (by key: the ids of its runs on the caller's machine) and its runs stand.

    `stored`: their pauses, ended or not (`fact.api.pool_pauses.stored`).
    """
    if not on_machine:
        return []
    pauses = {p.pool: p for p in stored if p.active(now())}
    runs = await _runs(settings, session, on_machine)
    return [
        PoolStanding(
            pool=pool,
            pause=PauseEnd(until=pauses[pool].paused_until) if pool in pauses else None,
            runs=runs.get(pool, []),
        )
        for pool in on_machine
    ]


async def _runs(
    settings: Settings, session: AsyncSession, on_machine: Mapping[str, Sequence[str]]
) -> dict[str, list[RunStanding]]:
    ours = Run.pool.in_(sorted(on_machine))
    projects = select(Project.id).where(Project.name.in_(sorted({pool_owner(pool) for pool in on_machine})))
    paused = await paused_runs(settings, session, or_(ours, and_(Run.pool.is_(None), Run.project_id.in_(projects))))
    listed_in = {run_id: pool for pool, run_ids in on_machine.items() for run_id in run_ids}
    query = (
        select(Run.id, Run.task_key, Run.status, Run.pool)
        .where(
            Run.status.in_(OPEN_RUN_STATUSES),
            or_(Run.id.in_(paused), and_(Run.id.in_(listed_in), ours)),
        )
        .order_by(Run.created_at, Run.id)
    )
    rows = (await session.execute(query)).all()
    stages = await current_stages(session, [row.id for row in rows if row.id not in paused])
    found: dict[str, list[RunStanding]] = defaultdict(list)
    for row in rows:
        pause, stage = paused.get(row.id), stages.get(row.id)
        pool = listed_in.get(row.id) or row.pool or (pause.pool if pause is not None else None)
        if pool is None:  # no pool yet, and none paused it: its budget did, or no runner is connected
            continue
        found[pool].append(
            RunStanding(
                id=row.id,
                task=short_key(row.task_key),
                status="paused" if pause is not None else row.status,
                stage=stage.label if stage is not None else None,
            )
        )
    return found
