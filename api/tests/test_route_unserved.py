"""On a real Temporal server, a `route` call that times out says whether a worker ever took it."""

from datetime import timedelta

import pytest
import temporal_server
from fact.api import routing
from fact.core.activity_contract import workflow_queue
from fact.core.hooks import HOOK_WORKFLOW, HookInput, HookOutput, TaskInfo
from temporalio import workflow
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

INFO = TaskInfo(key="gh:acme/app#4", source="github", title="A task")


@workflow.defn(name=HOOK_WORKFLOW)
class SlowHook:
    @workflow.run
    async def run(self, _spec: HookInput) -> HookOutput:
        await workflow.sleep(3600)
        raise AssertionError


async def test_a_call_no_worker_took_is_unserved_and_one_a_worker_took_is_the_hooks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(routing, "ROUTE_TIMEOUT", timedelta(seconds=2))
    async with await temporal_server.start_local(data_converter=pydantic_data_converter) as env:
        with pytest.raises(routing.RoutingError) as nobody:
            await routing.route(env.client, "acme", INFO)
        async with Worker(
            env.client,
            task_queue=workflow_queue("acme"),
            workflows=[SlowHook],
            workflow_runner=UnsandboxedWorkflowRunner(),
        ):
            with pytest.raises(routing.RoutingError) as slow:
                await routing.route(env.client, "acme", INFO)

    assert (nobody.value.timeout, nobody.value.unserved) == (True, True)
    assert (slow.value.timeout, slow.value.unserved) == (True, False)
