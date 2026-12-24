"""On a real Temporal server, a kept `route` call answers later, and a new current version drops and ends it."""

from datetime import timedelta

import pytest
import temporal_server
from fact.api import routing
from fact.api.kept_routes import scheduled_route
from fact.core.activity_contract import workflow_queue
from fact.core.hooks import HOOK_WORKFLOW, HookInput, HookOutput, TaskInfo
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from temporalio import workflow
from temporalio.api.workflowservice.v1 import SetWorkerDeploymentCurrentVersionRequest
from temporalio.client import Client, WorkflowExecutionStatus
from temporalio.common import VersioningBehavior, WorkerDeploymentVersion
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.worker import UnsandboxedWorkflowRunner, Worker, WorkerDeploymentConfig

QUEUE = workflow_queue("acme")
INFO = TaskInfo(key="gh:acme/app#4", source="github", title="A task")


@workflow.defn(name=HOOK_WORKFLOW)
class LateHook:
    """Answer once the test says so."""

    def __init__(self) -> None:
        self.answered = False

    @workflow.signal
    def answer(self) -> None:
        self.answered = True

    @workflow.run
    async def run(self, _spec: HookInput) -> HookOutput:
        await workflow.wait_condition(lambda: self.answered)
        return HookOutput(result='"standard"', build_id="v1")


async def _make_current(client: Client, build_id: str) -> None:
    request = SetWorkerDeploymentCurrentVersionRequest(
        namespace=client.namespace,
        deployment_name=QUEUE,
        build_id=build_id,
        allow_no_pollers=True,
        ignore_missing_task_queues=True,
    )
    await client.workflow_service.set_worker_deployment_current_version(request)


async def test_a_kept_call_answers_later_and_a_new_version_drops_it(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routing, "ROUTE_TIMEOUT", timedelta(seconds=2))
    config = WorkerDeploymentConfig(
        version=WorkerDeploymentVersion(deployment_name=QUEUE, build_id="v1"),
        use_worker_versioning=True,
        default_versioning_behavior=VersioningBehavior.PINNED,
    )
    async with (
        app.state.sessions() as session,
        await temporal_server.start_local(data_converter=pydantic_data_converter) as env,
    ):
        row = MirroredTask(key=INFO.key, project="acme")
        session.add(row)
        await _make_current(env.client, "v1")

        async def ask() -> routing.Routed:
            return await scheduled_route(session, env.client, "acme", row, INFO)

        async def kept() -> str:
            """Route with a hook too slow to answer; the workflow id of the call recorded."""
            with pytest.raises(routing.RoutingError) as slow:
                await ask()
            assert slow.value.kept is not None
            assert (row.route_call_id, row.route_call_build) == (slow.value.kept.workflow_id, "v1")
            return slow.value.kept.workflow_id

        with pytest.raises(routing.RoutingError) as nobody:
            await ask()
        assert (nobody.value.unserved, row.route_call_id) == (True, None)

        async with Worker(
            env.client,
            task_queue=QUEUE,
            workflows=[LateHook],
            workflow_runner=UnsandboxedWorkflowRunner(),
            deployment_config=config,
        ):
            late = env.client.get_workflow_handle(await kept())
            assert await kept() == late.id  # still running: the same call
            await late.signal(LateHook.answer)
            await late.result()
            assert await ask() == routing.Routed(workflow="standard", build_id="v1")
            assert row.route_call_id is None

            stale = env.client.get_workflow_handle(await kept())
            await _make_current(env.client, "v2")  # nothing runs it yet
            with pytest.raises(routing.RoutingError) as again:
                await ask()
        assert (again.value.unserved, row.route_call_id) == (True, None)
        assert (await stale.describe()).status == WorkflowExecutionStatus.TERMINATED
