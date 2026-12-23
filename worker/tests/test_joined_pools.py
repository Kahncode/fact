"""A runner serves a version on every pool of its project it has, a pool joined later included."""

from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fact.core.runner_settings import RunnerPool
from fact.core.settings import Settings
from fact.worker import joined_pools
from fact.worker.joined_pools import join_pools
from fact.worker.load_errors import SECRET, WorkflowLoadError
from fact.worker.loader import ProjectWorkflows
from fact.worker.version_workers import Machine, VersionWorkers, served_pool

ACME = ProjectWorkflows("acme", "acme/home", "a" * 40, Path("acme"), "v1", (), pool=served_pool("acme/pc"))
PC, SPARE = "acme/pc", "acme/spare"


class PoolWorkers:
    """Stands in for Temporal's workers: which pools have the version's workers running."""

    def __init__(self) -> None:
        self.running: list[str] = []

    @asynccontextmanager
    async def on(self, pool: str):  # noqa: ANN201
        self.running.append(pool)
        try:
            yield
        finally:
            self.running.remove(pool)


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> PoolWorkers:
    made = PoolWorkers()
    monkeypatch.setattr(VersionWorkers, "_workers", lambda _self, _version: [])
    monkeypatch.setattr(VersionWorkers, "_pool_workers", lambda _self, version: [made.on(version.pool.name)])
    return made


def _runner(*pools: str) -> VersionWorkers:
    entries = {pool: RunnerPool(pool=pool, type="local") for pool in pools}
    machine = Machine("m1", dict.fromkeys(pools), pools=entries)  # type: ignore[arg-type] - no slot is taken here
    settings = Settings(temporal={"jwt": True})  # it registers no namespace
    return VersionWorkers(None, settings, None, None, None, machine)  # type: ignore[arg-type] - never reached


def _join(workers: VersionWorkers, pool: str) -> None:
    assert workers.machine is not None
    workers.machine.slots[pool] = None  # type: ignore[index] - the runner's own dict, as `RunnerPools` fills it
    workers.machine.pools[pool] = RunnerPool(pool=pool, type="local")  # type: ignore[index]


async def test_a_version_runs_on_each_of_its_projects_pools_and_no_others(fake: PoolWorkers) -> None:
    async with _runner(PC, SPARE, "beta/pc").run(ACME):
        assert sorted(fake.running) == [PC, SPARE]

    assert fake.running == []


async def test_a_pool_joined_later_gets_the_running_versions_workers(fake: PoolWorkers) -> None:
    workers = _runner(PC)
    async with workers.run(ACME):
        _join(workers, SPARE)
        assert (workers.serves(PC), workers.serves(SPARE)) == (True, False)

        await join_pools(workers)
        await join_pools(workers)  # the next round starts none twice

        assert workers.serves(SPARE)
        assert sorted(fake.running) == [PC, SPARE]


async def test_a_joined_pool_without_a_secret_waits_for_it_and_the_others_go_on(
    fake: PoolWorkers, monkeypatch: pytest.MonkeyPatch
) -> None:
    lacking = True

    def check(_project: str, _workflows: object, _held: object) -> None:
        if lacking:
            message = "no TOKEN here"
            raise WorkflowLoadError(message, cause=SECRET, subject="TOKEN")

    monkeypatch.setattr(joined_pools, "check_secrets", check)
    workers = _runner(PC)
    async with workers.run(ACME):
        _join(workers, SPARE)
        await join_pools(workers)
        assert workers.machine is not None
        assert (fake.running, workers.machine.missing_secrets) == ([PC], {SPARE: ["TOKEN"]})

        lacking = False
        await join_pools(workers)

        assert (sorted(fake.running), workers.machine.missing_secrets) == ([PC, SPARE], {})
