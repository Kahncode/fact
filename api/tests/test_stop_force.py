"""A forced stop through the API: the workflow is terminated, and the API records the run and holds its issue."""

from collections.abc import AsyncIterator, Iterator
from http import HTTPStatus
from pathlib import Path

import pytest
import temporal_server
from fact.core.enums import RunOutcome, RunStatus, RunTrigger
from fact.core.github import app as github_app
from fact.core.models import Run
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from issues_env import PROJECT, FakeApp, FakeIssues, write_issues_config
from temporalio.client import Client, WorkflowExecutionStatus
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment

TASK = "gh:acme/app#12"


class _Connection:
    address = "test"

    def __init__(self, client: Client) -> None:
        self._client = client

    async def client(self, namespace: str | None = None) -> Client:  # noqa: ARG002 - every namespace alike
        return self._client


@pytest.fixture(scope="module")
async def env() -> AsyncIterator[WorkflowEnvironment]:
    async with await temporal_server.start_time_skipping(data_converter=pydantic_data_converter) as e:
        yield e


@pytest.fixture
def github() -> FakeIssues:
    return FakeIssues()


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, github: FakeIssues) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: FakeApp(github))
    reset_settings()
    yield Settings()
    reset_settings()


async def _run(client: AsyncClient, workflow_id: str) -> str:
    body = {"workflow_id": workflow_id, "project": PROJECT, "task_key": TASK, "workflow_type": "waits"}
    response = await client.post("/api/v1/run-records", json=body)
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()["id"]


async def test_force_stop_terminates_with_no_worker_and_holds_the_issue(
    app: FastAPI, client: AsyncClient, env: WorkflowEnvironment, github: FakeIssues
) -> None:
    app.state.temporal = _Connection(env.client)
    settings = app.state.settings
    app.state.settings = settings.model_copy(update={"ui": settings.ui.model_copy(update={"url": "http://fact.test"})})
    run_id = await _run(client, "run-force-1")
    handle = await env.client.start_workflow("waits", id="run-force-1", task_queue="no-worker-serves-this")
    step = {"stage_id": "implement", "executor": "agent", "attempt": 1, "started_at": "2026-01-01T00:00:00Z"}
    step_id = (await client.post(f"/api/v1/runs/{run_id}/steps", json=step)).json()["id"]
    failed = {
        "run_id": run_id,
        "notification_type": "run_failed",
        "title": "failed",
        "dedupe_key": f"{run_id}:run_failed",
    }
    assert (await client.post("/api/v1/notifications", json=failed)).status_code == HTTPStatus.CREATED

    stopped = await client.post(f"/api/v1/runs/{run_id}/stop", json={"reason": "old version", "force": True})

    assert stopped.status_code == HTTPStatus.ACCEPTED, stopped.text
    assert stopped.json() == {"run_id": run_id, "human_touches": 1, "hold_error": ""}
    assert (await handle.describe()).status == WorkflowExecutionStatus.TERMINATED
    async with app.state.sessions() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        assert (run.status, run.outcome) == (RunStatus.FINISHED, RunOutcome.STOPPED)
        assert run.ended_at is not None
    steps = {s["id"]: s for s in (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"]}
    assert (steps[step_id]["status"], steps[step_id]["outcome"]) == ("finished", "failed_error")
    inbox = (await client.get("/api/v1/notifications")).json()["items"]
    assert inbox == []  # a stopped run's failure no longer applies, and the stop sends no `task_held`
    assert github.labels(12) >= {"fact:needs-human", "fact:ready"}
    assert ("POST", "/repos/acme/app/issues/12/comments") in github.writes
    assert f"http://fact.test/projects/{PROJECT}/runs/{run_id}" in github.comments[-1]  # the run page, not Temporal


async def test_force_stop_records_a_run_already_gone_from_temporal(
    app: FastAPI, client: AsyncClient, env: WorkflowEnvironment, github: FakeIssues
) -> None:
    """A run terminated by hand in Temporal still shows running: a forced stop records its end."""
    app.state.temporal = _Connection(env.client)
    run_id = await _run(client, "run-force-2")

    stopped = await client.post(f"/api/v1/runs/{run_id}/stop", json={"force": True})

    assert stopped.status_code == HTTPStatus.ACCEPTED, stopped.text
    assert (await client.get(f"/api/v1/runs/{run_id}")).json()["outcome"] == RunOutcome.STOPPED
    assert "fact:needs-human" in github.labels(12)


async def test_force_stop_of_a_planning_run_leaves_its_task_alone(
    app: FastAPI, client: AsyncClient, env: WorkflowEnvironment, github: FakeIssues
) -> None:
    """A planning run's stop keeps its draft and tells its task nothing, as the workflow's own end would."""
    app.state.temporal = _Connection(env.client)
    run_id = await _run(client, "run-force-3")
    async with app.state.sessions() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        run.trigger = RunTrigger.PLAN
        await session.commit()

    stopped = await client.post(f"/api/v1/runs/{run_id}/stop", json={"force": True})

    assert stopped.status_code == HTTPStatus.ACCEPTED, stopped.text
    assert stopped.json()["hold_error"] == ""
    assert (await client.get(f"/api/v1/runs/{run_id}")).json()["outcome"] == RunOutcome.STOPPED
    assert "fact:needs-human" not in github.labels(12)
    assert ("POST", "/repos/acme/app/issues/12/comments") not in github.writes
