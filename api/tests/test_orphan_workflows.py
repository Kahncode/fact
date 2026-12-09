"""The task sync terminates each open workflow over 5 minutes old that no run row holds, never `fire_schedule`."""

import asyncio
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path

import pytest
import temporal_server
from fact.api.sync.orphans import ORPHAN, terminate_orphans
from fact.core.activity_contract import FIRE_SCHEDULE
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from issues_env import PROJECT, write_issues_config
from temporalio.client import Client, WorkflowExecutionStatus, WorkflowHandle
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment

QUEUE = "no-worker-serves-this"


class _Connection:
    address = "test"

    def __init__(self, client: Client) -> None:
        self._client = client

    async def client(self) -> Client:
        return self._client


@pytest.fixture(scope="module")
async def env() -> AsyncIterator[WorkflowEnvironment]:
    async with await temporal_server.start_local(data_converter=pydantic_data_converter) as e:
        yield e


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    reset_settings()
    yield Settings()
    reset_settings()


async def _visible(client: Client, ids: set[str]) -> None:
    """Wait until visibility lists every workflow of `ids` open."""
    for _ in range(100):
        listed = {w.id async for w in client.list_workflows("ExecutionStatus = 'Running'")}
        if ids <= listed:
            return
        await asyncio.sleep(0.1)
    pytest.fail(f"Temporal never listed {ids - listed}")


async def _status(handle: WorkflowHandle) -> WorkflowExecutionStatus | None:
    return (await handle.describe()).status


async def test_an_old_workflow_without_a_run_row_is_terminated_and_fire_schedule_never(
    app: FastAPI, client: AsyncClient, env: WorkflowEnvironment
) -> None:
    app.state.temporal = _Connection(env.client)
    body = {"workflow_id": "run-kept-1", "project": PROJECT, "task_key": "gh:acme/app#12", "workflow_type": "waits"}
    assert (await client.post("/api/v1/run-records", json=body)).status_code == HTTPStatus.CREATED
    kept = await env.client.start_workflow("waits", id="run-kept-1", task_queue=QUEUE)
    orphan = await env.client.start_workflow("waits", id="run-orphan-1", task_queue=QUEUE)
    fire = await env.client.start_workflow(FIRE_SCHEDULE, id="fire-fact-schedule-x", task_queue=QUEUE)
    await _visible(env.client, {kept.id, orphan.id, fire.id})

    young = await terminate_orphans(app.state, datetime.now(UTC))  # each started a moment ago: left
    old = await terminate_orphans(app.state, datetime.now(UTC) + timedelta(minutes=10))

    assert (young, old) == ([], [orphan.id])
    assert await _status(orphan) == WorkflowExecutionStatus.TERMINATED
    assert await _status(kept) == WorkflowExecutionStatus.RUNNING
    assert await _status(fire) == WorkflowExecutionStatus.RUNNING
    history = await orphan.fetch_history()
    terminated = [e for e in history.events if e.HasField("workflow_execution_terminated_event_attributes")]
    assert terminated[0].workflow_execution_terminated_event_attributes.reason == ORPHAN


async def test_a_listing_that_fails_terminates_nothing(app: FastAPI, env: WorkflowEnvironment) -> None:
    app.state.temporal = _Connection(
        await Client.connect(env.client.service_client.config.target_host, namespace="gone")
    )

    assert await terminate_orphans(app.state, datetime.now(UTC) + timedelta(minutes=10)) == []
