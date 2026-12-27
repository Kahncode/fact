"""A runner holds a pool while its project's workflows do not run on it, and says why in its heartbeat."""

import asyncio
from collections.abc import Callable
from contextlib import asynccontextmanager

import pytest
from config_world import OLD_SHA, version
from fact.core.capacity import ServingState
from fact.core.pools import pool_owner
from fact.worker.serving_holds import Cause, Serving, ServingHolds
from fact.worker.version_stacks import WorkerStacks
from fact.worker.wake import Wake

POOLS = ["acme/pc"]


def _serving(serves: Callable[[str], bool], failure: Cause | None = None) -> Serving:
    return Serving(serves, lambda _project: True, lambda _pool: failure)


async def test_a_pool_is_held_until_its_projects_workers_run_and_again_once_they_stop() -> None:
    @asynccontextmanager
    async def workers(_version: object):  # noqa: ANN202
        yield

    stacks, holds, acme = WorkerStacks(workers), ServingHolds(POOLS, replaces=False), version(OLD_SHA, project="acme")

    assert dict(holds) == {"acme/pc": "still getting the acme project ready"}
    heartbeat = Wake()
    holds.started(_serving(lambda pool: stacks.serves(pool_owner(pool))), heartbeat)
    async with asyncio.timeout(1):
        await heartbeat.sleep(60)  # woken: advertised at once, not at the next heartbeat
    assert holds.state("acme/pc") == ServingState.LOADING  # joined to a started runner: still its first load
    await stacks.start(acme)
    assert (dict(holds), holds.state("acme/pc")) == ({}, None)
    await stacks.stop(acme)
    assert holds.state("acme/pc") == ServingState.STOPPED


@pytest.mark.parametrize(
    ("cause", "says"),
    [
        (Cause("no space left on device\nstep 3 of 9"), "tries again shortly: no space left on device"),
        (Cause(".fact/ fails fact.sdk.check", settled=True), "tries again at the next commit: .fact/ fails"),
    ],
)
def test_a_first_load_that_failed_is_said_with_its_cause(cause: Cause, says: str) -> None:
    holds = ServingHolds(POOLS, replaces=False)
    holds.started(_serving(lambda _pool: False, cause), Wake())

    assert holds.state("acme/pc") == ServingState.FAILED
    assert says in holds["acme/pc"]
    assert "step 3" not in holds["acme/pc"]


def test_a_project_no_longer_listed_loads_anew_instead_of_counting_as_stopped() -> None:
    served, listed = [True], [True]
    holds = ServingHolds(POOLS, replaces=False)
    holds.started(Serving(lambda _pool: served[0], lambda _project: listed[0], lambda _pool: None), Wake())
    assert holds.state("acme/pc") is None

    served[0] = listed[0] = False  # paused with nothing open
    assert holds.state("acme/pc") == ServingState.LOADING
    listed[0] = True
    assert holds.state("acme/pc") == ServingState.LOADING


async def test_workers_that_cannot_start_or_that_end_say_why() -> None:
    failing = True

    @asynccontextmanager
    async def workers(_version: object):  # noqa: ANN202
        if failing:
            message = "namespace refused"
            raise RuntimeError(message)
        yield

    stacks, acme = WorkerStacks(workers), version(OLD_SHA, project="acme")
    with pytest.raises(RuntimeError):
        await stacks.start(acme)
    assert stacks.project_failure("acme") == "namespace refused"

    failing = False
    await stacks.start(acme)
    assert stacks.project_failure("acme") is None
    await stacks.stop(acme)


def test_an_upgrade_holds_nothing_while_the_older_generation_still_runs_the_projects() -> None:
    assert dict(ServingHolds(POOLS, replaces=True)) == {}
