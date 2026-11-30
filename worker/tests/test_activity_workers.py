"""Every registered activity has a spec, and runs on the queue of its zone: workspace steps on the handle's queue."""

from pathlib import Path

import httpx
import pytest
from fact.core.activity_contract import (
    ACTIVITY_SPECS,
    AGENT_STEP,
    CONTROL_QUEUE,
    PREPARE_WORKSPACE,
    SHELL_STEP,
    UnknownActivityError,
    spec_for,
)
from fact.core.pools import RunnerPoolSettings
from fact.core.settings import Settings
from fact.core.version import VERSION
from fact.worker.activity_workers import activity_name, by_zone
from fact.worker.loader import ProjectWorkflows
from fact.worker.runners import LocalRunner
from fact.worker.version_workers import factory_activities, project_runner
from standard_env import POOL_QUEUE, RUNNER_QUEUE
from standard_harness import FakeActivities, run_standard
from temporalio import activity


@activity.defn(name="unspecified_step")
async def unspecified_step() -> None:
    pass


async def test_every_activity_the_worker_registers_has_a_spec(settings: Settings) -> None:
    async with httpx.AsyncClient() as http:
        activities = factory_activities(settings, http, LocalRunner(settings), None)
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


@pytest.mark.parametrize("kind", ["local", "docker"])
def test_a_versions_handles_name_its_machines_queue_on_its_pool(settings: Settings, kind: str) -> None:
    pool = RunnerPoolSettings(name="p", kind=kind)  # type: ignore[arg-type]
    project = ProjectWorkflows("acme", "acme/home", "b" * 40, Path("checkout"), VERSION, (), pool=pool)
    assert project_runner(settings, project, LocalRunner(settings), None, "m1").task_queue == "runner-p-m1"
