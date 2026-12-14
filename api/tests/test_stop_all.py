"""Stop all (the kill switch): every open run is stopped gracefully, as Stop does one, with the person's reason."""

import asyncio
from collections.abc import AsyncIterator
from http import HTTPStatus

import pytest
import temporal_server
from fastapi import FastAPI
from httpx import AsyncClient
from temporalio import workflow
from temporalio.client import Client
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

QUEUE = "wf-test"


@workflow.defn(name="waits", sandboxed=False)
class Waits:
    """Waits until canceled, then returns the reason it was given, which `FactWorkflow.stop` writes in the note."""

    @workflow.run
    async def run(self) -> str:
        try:
            await workflow.wait_condition(lambda: False)
        except asyncio.CancelledError:
            return f"stopped: {workflow.cancellation_reason()}"
        return "never"


class _Connection:
    address = "test"

    def __init__(self, client: Client) -> None:
        self._client = client

    async def client(self, namespace: str | None = None) -> Client:  # noqa: ARG002 - every namespace alike
        return self._client


@pytest.fixture
async def env() -> AsyncIterator[WorkflowEnvironment]:
    async with await temporal_server.start_time_skipping(data_converter=pydantic_data_converter) as e:
        yield e


async def _run(client: AsyncClient, workflow_id: str, task_key: str) -> str:
    body = {"workflow_id": workflow_id, "project": "fact", "task_key": task_key, "workflow_type": "waits"}
    response = await client.post("/api/v1/run-records", json=body)
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()["id"]


async def test_stop_all_stops_every_open_run_with_the_reason(
    app: FastAPI, client: AsyncClient, env: WorkflowEnvironment
) -> None:
    app.state.temporal = _Connection(env.client)
    first, second = await _run(client, "run-all-1", "task:A"), await _run(client, "run-all-2", "task:B")
    ended = await _run(client, "run-all-3", "task:C")
    await client.patch(f"/api/v1/runs/{ended}", json={"status": "finished", "outcome": "succeeded"})
    async with Worker(env.client, task_queue=QUEUE, workflows=[Waits]):
        handles = [
            await env.client.start_workflow(Waits.run, id=w, task_queue=QUEUE) for w in ("run-all-1", "run-all-2")
        ]

        response = await client.post("/api/v1/admin/runs/stop", json={"reason": "an incident"})

        assert response.status_code == HTTPStatus.ACCEPTED, response.text
        assert response.json() == {"stopped": [first, second], "failed": []}  # the ended run is left alone
        assert [await h.result() for h in handles] == ["stopped: an incident"] * 2


async def test_stop_all_needs_a_reason(client: AsyncClient) -> None:
    assert (await client.post("/api/v1/admin/runs/stop", json={"reason": " "})).status_code == (
        HTTPStatus.UNPROCESSABLE_CONTENT
    )
