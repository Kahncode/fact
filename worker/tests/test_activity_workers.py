"""Every registered activity has a spec, and runs on the queue of its zone: workspace steps on the handle's queue."""

from pathlib import Path

import httpx
import pytest
from fact.core.activity_contract import AGENT_STEP, CONTROL_QUEUE, PREPARE_WORKSPACE, SHELL_STEP
from fact.core.activity_specs import ACTIVITY_SPECS, UnknownActivityError, spec_for
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.pools import RunnerPoolSettings, keyed
from fact.core.runner_settings import RunnerPool
from fact.core.settings import Settings
from fact.core.version import VERSION
from fact.worker.activity_workers import activity_name, by_zone
from fact.worker.factory_worker import FactoryActivities
from fact.worker.loader import ProjectWorkflows
from fact.worker.machine_slots import MachineSlots
from fact.worker.namespaces import TemporalClients
from fact.worker.runners import LocalRunner
from fact.worker.slots import Slots
from fact.worker.version_workers import Machine, VersionWorkers, factory_activities, project_runner
from standard_env import POOL_QUEUE, RUNNER_QUEUE
from standard_fakes import FakeActivities
from standard_harness import run_standard
from temporal_env import time_skipping_env
from temporalio import activity
from temporalio.client import Client


@activity.defn(name="unspecified_step")
async def unspecified_step() -> None:
    pass


async def test_every_activity_the_worker_registers_has_a_spec(settings: Settings) -> None:
    async with httpx.AsyncClient() as http:
        activities = factory_activities(settings, http, LocalRunner(settings), None)
        activities.append(FactoryActivities(settings.api_url, http).fire_scheduled_task)  # the factory worker's
    zones = by_zone(activities)
    assert sorted(activity_name(fn) for fns in zones.values() for fn in fns) == sorted(ACTIVITY_SPECS)


def test_an_activity_without_a_spec_is_refused() -> None:
    with pytest.raises(UnknownActivityError, match="unspecified_step"):
        by_zone([unspecified_step])


async def test_prepare_goes_to_the_pool_and_every_later_workspace_step_to_the_handles_queue() -> None:
    fakes = FakeActivities()
    await run_standard(fakes, "run-routed")
    ran = {name for name, _ in fakes.queues}
    assert {AGENT_STEP, SHELL_STEP} <= ran

    def queue(name: str) -> str:
        if name == PREPARE_WORKSPACE:
            return POOL_QUEUE  # the run has no handle yet
        return RUNNER_QUEUE if spec_for(name).zone == "workspace" else CONTROL_QUEUE  # the fake handle's

    assert {(name, q) for name, q in fakes.queues} == {(name, queue(name)) for name in ran}


@pytest.mark.parametrize("run_type", ["local", "docker"])
def test_a_versions_handles_name_its_machines_queue_on_its_pool(settings: Settings, run_type: str) -> None:
    pool, run = keyed("acme", RunnerPoolSettings(name="p")), RunnerPool(pool="acme/p", type=run_type)  # type: ignore[arg-type]
    project = ProjectWorkflows("acme", "acme/home", "b" * 40, Path("checkout"), VERSION, (), pool=pool, run=run)
    assert (
        project_runner(settings, project, LocalRunner(settings), None, Machine("m1", {})).task_queue
        == "runner-acme.p-m1"
    )


async def test_a_runner_runs_its_pools_versions_on_its_machines_queue_and_prepares_from_the_pools(
    settings: Settings, tmp_path: Path
) -> None:
    env = await time_skipping_env()
    served = keyed("acme", RunnerPoolSettings(name="p"))
    machine = Machine("m1", {"acme/p": Slots("acme/p", MachineSlots(1), tmp_path / "slots.json")})
    async with httpx.AsyncClient() as http:
        workers = VersionWorkers(clients(env.client, settings), settings, http, LocalRunner(settings), None, machine)

        def queues(pool: RunnerPoolSettings) -> list[str]:
            run = RunnerPool(pool=pool.name, type="local")
            project = ProjectWorkflows("acme", "acme/home", "b" * 40, Path("checkout"), VERSION, (), pool=pool, run=run)
            assert workers._workers(project) == []  # noqa: SLF001 - no control queue, no workflow worker
            made = workers._pool_workers(project)  # noqa: SLF001 - what `run` enters on each pool
            assert {w.client.namespace for w in made} <= {"fact-acme"}  # the project's own namespace
            return sorted(w.task_queue for w in made)

        assert queues(served) == ["past-cap-acme.p", "runner-acme.p", "runner-acme.p-m1"]
        assert queues(keyed("acme", RunnerPoolSettings(name="other"))) == []  # a pool it does not serve


async def test_the_built_ins_workspace_workers_run_apart_on_each_pool_and_never_twice_on_one_queue(
    tmp_path: Path,
) -> None:
    settings, env = Settings(data_dir=tmp_path), await time_skipping_env()
    machine = Machine("m1", {"beta/p": Slots("beta/p", MachineSlots(1), tmp_path / "slots.json")})
    async with httpx.AsyncClient() as http:
        workers = VersionWorkers(clients(env.client, settings), settings, http, LocalRunner(settings), None, machine)
        pool, run = keyed("beta", RunnerPoolSettings(name="p")), RunnerPool(pool="beta/p", type="local")
        builtin = ProjectWorkflows(
            "beta", "beta/home", "b" * 40, Path("b"), VERSION, (), pool=pool, run=run, built_in=True
        )

        assert workers._workers(builtin) == []  # noqa: SLF001 - what `run` enters: no workspace worker
        on_pool = sorted(w.task_queue for w in workers._pool_workers(builtin))  # noqa: SLF001 - what `run_pool` enters

    assert on_pool == ["past-cap-beta.p", "runner-beta.p", "runner-beta.p-m1"]


async def test_a_runner_serves_the_factory_project_on_the_factorys_own_pools_alone(tmp_path: Path) -> None:
    entries = [RunnerPool(pool="a/e", type="local"), RunnerPool(pool="_factory/f", type="local")]
    settings = Settings(data_dir=tmp_path)
    env = await time_skipping_env()
    slots = {e.pool: Slots(e.pool, MachineSlots(1), tmp_path / f"{e.pool.replace('/', '.')}.json") for e in entries}
    machine = Machine("m9", slots, pools={e.pool: e for e in entries})
    async with httpx.AsyncClient() as http:
        workers = VersionWorkers(clients(env.client, settings), settings, http, LocalRunner(settings), None, machine)
        own = keyed(FACTORY_PROJECT, RunnerPoolSettings(name="f"))
        factory = ProjectWorkflows(FACTORY_PROJECT, "acme/fact", "b" * 40, Path("f"), VERSION, (), pool=own)

        assert workers._workers(factory) == []  # noqa: SLF001 - its workflows are the control worker's
        made = [w for one in workers.pools_of(factory) for w in workers._pool_workers(one)]  # noqa: SLF001
        queues = sorted(w.task_queue for w in made)

    assert {w.client.namespace for w in made} == {"default"}  # the factory's runs stay in its own namespace
    # never project a's pool: a's AI edit is a's own run, served by its built-in version (`fact.worker.builtin_versions`)
    assert queues == ["past-cap-_factory.f", "runner-_factory.f", "runner-_factory.f-m9"]


def clients(client: Client, settings: Settings) -> TemporalClients:
    return TemporalClients(client, settings.temporal)
