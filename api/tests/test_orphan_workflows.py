"""The foreman terminates each open workflow over 5 minutes old that no run row holds, never `fire_schedule`."""

import re
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path

import pytest
import temporal_server
from fact.api.foreman.orphans import ORPHAN, terminate_orphans
from fact.core.activity_contract import FIRE_SCHEDULE
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from issues_env import PROJECT, write_issues_config
from temporalio.client import Client, WorkflowExecution, WorkflowExecutionStatus, WorkflowHandle
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment

QUEUE = "no-worker-serves-this"
QUERY = re.compile(
    r"ExecutionStatus = 'Running' AND StartTime < '(?P<before>[^']+)' AND WorkflowType != '(?P<not>[^']+)'"
)


class _Connection:
    address = "test"

    def __init__(self, client: Client) -> None:
        self._client = client

    async def client(self, namespace: str | None = None) -> Client:  # noqa: ARG002 - every namespace alike
        return self._client


class _Listed:
    """
    The real client, but its listing answers the foreman's query from the workflows the test started.

    Temporal's listing reads its visibility store, which a dev server writes asynchronously after a start, with no event
    to wait for: a listing right after `start_workflow` misses it. Describing a workflow reads it at once.
    """

    def __init__(self, client: Client) -> None:
        self._client = client
        self.started: list[WorkflowHandle] = []

    def __getattr__(self, name: str) -> object:
        return getattr(self._client, name)

    async def client(self, namespace: str | None = None) -> _Listed:  # noqa: ARG002 - every namespace alike
        return self

    async def list_workflows(self, query: str) -> AsyncIterator[WorkflowExecution]:
        """Yield the started workflows the foreman's query matches; any other query fails the test."""
        match = QUERY.fullmatch(query)
        assert match is not None, f"the foreman's query changed: {query}"
        before = datetime.fromisoformat(match["before"])
        for handle in self.started:
            execution = await handle.describe()
            running = execution.status == WorkflowExecutionStatus.RUNNING
            if running and execution.start_time < before and execution.workflow_type != match["not"]:
                yield execution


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


async def _status(handle: WorkflowHandle) -> WorkflowExecutionStatus | None:
    return (await handle.describe()).status


async def test_an_old_workflow_without_a_run_row_is_terminated_and_fire_schedule_never(
    app: FastAPI, client: AsyncClient, env: WorkflowEnvironment
) -> None:
    temporal = _Listed(env.client)
    app.state.temporal = temporal
    body = {"workflow_id": "run-kept-1", "project": PROJECT, "task_key": "gh:acme/app#12", "workflow_type": "waits"}
    assert (await client.post("/api/v1/run-records", json=body)).status_code == HTTPStatus.CREATED
    kept = await env.client.start_workflow("waits", id="run-kept-1", task_queue=QUEUE)
    orphan = await env.client.start_workflow("waits", id="run-orphan-1", task_queue=QUEUE)
    fire = await env.client.start_workflow(FIRE_SCHEDULE, id="fire-fact-schedule-x", task_queue=QUEUE)
    temporal.started += [kept, orphan, fire]

    young = await terminate_orphans(app.state, PROJECT, datetime.now(UTC))  # each started a moment ago: left
    old = await terminate_orphans(app.state, PROJECT, datetime.now(UTC) + timedelta(minutes=10))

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

    assert await terminate_orphans(app.state, PROJECT, datetime.now(UTC) + timedelta(minutes=10)) == []
