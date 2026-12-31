"""A runner holds a pool while its project's workflows do not run on it, and says why in its heartbeat."""

import asyncio
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from config_world import OLD_SHA, version
from fact.core.capacity import ServingState
from fact.core.pools import pool_owner
from fact.core.runner_settings import RunnerPool, RunnerSettings
from fact.core.settings import Settings
from fact.worker import sandboxes
from fact.worker.load_errors import Refused
from fact.worker.runner_pools import RunnerPools
from fact.worker.runners.base import ExecExit, ExecLine
from fact.worker.serving_holds import Cause, Serving, ServingHolds, holds_of, serving_of
from fact.worker.version_stacks import WorkerStacks
from fact.worker.wake import Wake
from pydantic import SecretStr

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
        (Cause("no space left on device\nstep 3 of 9"), "trying again shortly: no space left on device"),
        (Cause(".fact/ fails fact.sdk.check", settled=True), "trying again at the next commit: .fact/ fails"),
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


def test_a_pool_left_and_joined_again_loads_anew(tmp_path: Path) -> None:
    def settings(*keys: str) -> Settings:
        entries = [RunnerPool(pool=key, token=SecretStr("t")) for key in keys]
        return Settings(data_dir=tmp_path, api={"url": "http://api.test"}, runner=RunnerSettings(pools=entries))

    pools, served = RunnerPools(settings(*POOLS), None), [True]
    pools.start()
    holds = holds_of(pools, replaces=False)
    holds.started(_serving(lambda _pool: served[0]), Wake())
    assert holds.state("acme/pc") is None

    pools.reread(settings())
    served[0] = False
    pools.reread(settings(*POOLS))

    assert holds.state("acme/pc") == ServingState.LOADING


@pytest.mark.parametrize(("running", "state"), [(True, ServingState.LOADING), (False, ServingState.FAILED)])
def test_a_newer_versions_failed_load_fails_no_pool_while_a_version_runs(*, running: bool, state: ServingState) -> None:
    refused = Refused("acme", ".fact/ fails fact.sdk.check")
    versions = SimpleNamespace(
        workers=SimpleNamespace(serves=lambda _project: running, project_failure=lambda _project: None),
        failure=lambda _project: refused,
        watches=lambda _project: True,
    )
    workers = SimpleNamespace(serves=lambda _pool: False, failure=lambda _pool: None)
    holds = ServingHolds(POOLS, replaces=False)
    holds.started(serving_of(versions, workers), Wake())  # ty: ignore[invalid-argument-type] - stand-ins

    assert holds.state("acme/pc") == state


async def test_a_failed_sandbox_build_is_held_saying_what_ended_it(monkeypatch: pytest.MonkeyPatch) -> None:
    async def spawned(*_args: object) -> None:
        return None

    async def output(*_args: object):  # noqa: ANN202
        yield ExecLine(text="#5 [2/2] RUN make")
        yield ExecLine(text="ERROR: failed to solve: no space left on device")
        yield ExecLine(text="View build details: docker-desktop://dashboard/build/1")
        yield ExecExit(exit_code=1)

    monkeypatch.setattr(sandboxes, "spawn", spawned)
    monkeypatch.setattr(sandboxes, "stream", output)
    build = sandboxes.SandboxBuild("acme", "base", Path("sandbox"), "tag")
    with pytest.raises(sandboxes.SandboxError) as failed:
        await sandboxes.run_build(build, [])
    holds = ServingHolds(POOLS, replaces=False)
    holds.started(_serving(lambda _pool: False, Cause(str(failed.value))), Wake())

    assert holds["acme/pc"].endswith("(exit 1): ERROR: failed to solve: no space left on device")
