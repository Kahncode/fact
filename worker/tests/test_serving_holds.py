"""A runner holds a pool while its project's workflows do not run on it, and says why in its heartbeat."""

import asyncio
from contextlib import asynccontextmanager

from config_world import OLD_SHA, version
from fact.core.pools import pool_owner
from fact.worker.serving_holds import ServingHolds
from fact.worker.version_stacks import WorkerStacks
from fact.worker.wake import Wake

POOLS = ["acme/pc", "_factory/pc"]


async def test_a_pool_is_held_until_its_projects_workers_run_and_again_once_they_stop() -> None:
    @asynccontextmanager
    async def workers(_version: object):  # noqa: ANN202
        yield

    stacks, holds, acme = WorkerStacks(workers), ServingHolds(POOLS, replaces=False), version(OLD_SHA, project="acme")

    assert dict(holds) == {"acme/pc": "still getting the acme project ready"}  # never the factory's own pool
    heartbeat = Wake()
    holds.started(lambda pool: stacks.serves(pool_owner(pool)), heartbeat)
    async with asyncio.timeout(1):
        await heartbeat.sleep(60)  # woken: advertised at once, not at the next heartbeat
    assert "could not get the acme project running" in holds["acme/pc"]
    await stacks.start(acme)
    assert dict(holds) == {}
    await stacks.stop(acme)
    assert list(holds) == ["acme/pc"]


def test_an_upgrade_holds_nothing_while_the_older_generation_still_runs_the_projects() -> None:
    assert dict(ServingHolds(POOLS, replaces=True)) == {}
