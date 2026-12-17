"""A workflow that waits for a signal, and the versioned workers that pin it to theirs, on a real Temporal server."""

import asyncio
from collections.abc import Awaitable, Callable

import pytest
from temporalio import workflow
from temporalio.api.workflowservice.v1 import SetWorkerDeploymentCurrentVersionRequest
from temporalio.client import Client, WorkflowHandle
from temporalio.common import VersioningBehavior, WorkerDeploymentVersion
from temporalio.worker import UnsandboxedWorkflowRunner, Worker, WorkerDeploymentConfig

# drainage is checked every few minutes by default; the test cannot wait that long
FAST_DRAINAGE = [
    "--dynamic-config-value",
    'matching.wv.VersionDrainageStatusRefreshInterval="1s"',
    "--dynamic-config-value",
    'matching.wv.VersionDrainageStatusVisibilityGracePeriod="1s"',
]


@workflow.defn(name="waiter")
class Waiter:
    def __init__(self) -> None:
        self.done = False

    @workflow.signal
    def finish(self) -> None:
        self.done = True

    @workflow.run
    async def run(self) -> None:
        await workflow.wait_condition(lambda: self.done)


def worker(client: Client, queue: str, build_id: str) -> Worker:
    version = WorkerDeploymentVersion(deployment_name=queue, build_id=build_id)
    config = WorkerDeploymentConfig(
        version=version, use_worker_versioning=True, default_versioning_behavior=VersioningBehavior.PINNED
    )
    runner = UnsandboxedWorkflowRunner()  # the sandbox cannot re-import a test module
    return Worker(client, task_queue=queue, workflows=[Waiter], workflow_runner=runner, deployment_config=config)


async def make_current(client: Client, queue: str, build_id: str) -> None:
    request = SetWorkerDeploymentCurrentVersionRequest(
        namespace=client.namespace, deployment_name=queue, build_id=build_id, allow_no_pollers=True
    )
    for _ in range(50):  # the server registers a polling version shortly after the first poll
        try:
            await client.workflow_service.set_worker_deployment_current_version(request)
        except Exception:  # noqa: BLE001
            await asyncio.sleep(0.2)
        else:
            return
    pytest.fail(f"{queue}@{build_id} never became current")


async def pinned(handle: WorkflowHandle) -> bool:
    description = await handle.describe()
    info = description.raw_description.workflow_execution_info.versioning_info
    return info.behavior == VersioningBehavior.PINNED.value


async def until(predicate: Callable[[], Awaitable[bool]]) -> None:
    """Poll the server until `predicate` holds, for at most 30 s."""
    async with asyncio.timeout(30):
        while not await predicate():  # noqa: ASYNC110 - the server's state, not an event of ours
            await asyncio.sleep(0.5)
