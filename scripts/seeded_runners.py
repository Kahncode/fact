"""
The seeded API's runners (`scripts/seeded_api.py`): what Settings' Runners section shows of `demo`'s pool.

`demo/local` gets three runners, each a pool token bound to its machine with a heartbeat: `kryopc` (Docker, its two
slots held, one by the run waiting at the gate), `studio-mac` (Local) and `old-laptop`, unseen for long, Disconnected,
and a token never used, "Waiting to connect". None has a hold, which would make a runner problem outrank `demo`'s
Paused banner. Every other project's `local` pool gets one runner on the factory's credential, so no page
shows "No runner connected" (Project problems) and `demo`'s banner stays its Paused one (case 8).
"""

from datetime import UTC, datetime

from fact.api.auth import pool_tokens
from fact.core.models import Project
from fact.core.runner_models import RunnerHeartbeat
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

# a runner seen then is connected whenever a scenario runs: the seed is copied, never its clock
RUNNER_SEEN = datetime(2999, 1, 1, tzinfo=UTC)
LONG_AGO = datetime(2026, 1, 1, tzinfo=UTC)  # unseen since: Disconnected
VERSION = "0.15.0"


async def _bound(session: AsyncSession, pool: str, name: str, machine_id: str) -> None:
    """Make a token of `pool` named `name`, bound to `machine_id` as its first heartbeat binds it."""
    created = await pool_tokens.create(session, pool, name)
    created.row.machine_id = machine_id
    await session.commit()


async def seed_demo_runners(sessions: async_sessionmaker[AsyncSession], project: str, held_run: str) -> None:
    """Connect `project`'s `local` pool's runners, `held_run` holding one of `kryopc`'s slots; one token waiting."""
    pool = f"{project}/local"
    async with sessions() as session:
        await _bound(session, pool, "Samuel's PC", "kryopc")
        await _bound(session, pool, "Studio", "studio-mac")
        await _bound(session, pool, "Runner 3", "old-laptop")
        await pool_tokens.create(session, pool, "Runner 4")
        session.add_all(
            [
                RunnerHeartbeat(
                    pool=pool,
                    machine_id="kryopc",
                    slots=2,
                    free=0,
                    type="docker",
                    version=VERSION,
                    runs=[held_run],
                    shared=True,
                    last_seen=RUNNER_SEEN,
                ),
                RunnerHeartbeat(
                    pool=pool,
                    machine_id="studio-mac",
                    slots=2,
                    free=2,
                    type="local",
                    version=VERSION,
                    last_seen=RUNNER_SEEN,
                ),
                RunnerHeartbeat(
                    pool=pool,
                    machine_id="old-laptop",
                    slots=2,
                    free=2,
                    type="docker",
                    version="0.14.2",
                    last_seen=LONG_AGO,
                ),
            ]
        )
        await session.commit()


async def seed_runners(sessions: async_sessionmaker[AsyncSession]) -> None:
    """Connect a runner to each project's `local` pool that has none, on the factory's credential."""
    async with sessions() as session:
        connected = set(await session.scalars(select(RunnerHeartbeat.pool)))
        for name in await session.scalars(select(Project.name)):
            if (pool := f"{name}/local") in connected:
                continue
            session.add(RunnerHeartbeat(pool=pool, machine_id="seeded", slots=2, free=2, last_seen=RUNNER_SEEN))
        await session.commit()
