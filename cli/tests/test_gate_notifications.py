"""A run waiting at a gate shows up once in the inbox, end to end through the real activities and the API."""

import asyncio
from collections.abc import AsyncIterator, Iterator
from http import HTTPStatus
from pathlib import Path

import httpx
import pytest
import temporal_server
from api_bridge import TemporalStub, serve_api
from fact.core.activity_contract import CONTROL_QUEUE
from fact.core.enums import RunOutcome
from fact.core.local_auth import auth_headers
from fact.core.models import Project
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.types import RunInput, RunResult, Task
from fact.sdk import Workflow
from fact.sdk import workflow as fact_workflow
from fact.worker.activities.control import ControlActivities
from fact.worker.activities.gates import GateActivities
from fact.worker.activities.notify import NotifyActivities
from fact.worker.activities.task_status import TaskStatusActivities
from fastapi import FastAPI
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

QUEUE = "wf-acme"
WF_ID = "run-gh-acme-widget-902-1"
BASE = "http://test"
WAIT_S = 20.0
POLL_S = 0.05


@fact_workflow("gated")
class Gated(Workflow):
    """Opens one `needs_human` gate through `Workflow.gate`, then ends with the decision."""

    async def steps(self) -> RunResult:
        answer = await self.gate("needs_human", {"summary": "test still failing"})
        return RunResult(outcome=RunOutcome.NEEDS_HUMAN, summary=answer.decision)


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    config = tmp_path / "fact.yaml"
    config.write_text(
        f"data_dir: {(tmp_path / 'data').as_posix()}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv(CONFIG_VAR, str(config))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def api(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[FastAPI]:
    async with serve_api(settings, monkeypatch) as application:
        async with application.state.sessions() as session, session.begin():
            session.add(Project(name="acme", home_repo="acme/home"))
        yield application


async def _until_waiting(client: httpx.AsyncClient, run_id: str) -> None:
    """Wait until the run is `waiting` and its gate notification exists: both follow the gate opening."""
    async with asyncio.timeout(WAIT_S):
        while True:
            run = (await client.get(f"/api/v1/runs/{run_id}")).json()
            if run["status"] == "waiting" and (await client.get("/api/v1/notifications")).json()["items"]:
                return
            await asyncio.sleep(POLL_S)


async def test_a_run_waiting_at_a_gate_shows_up_once_in_the_inbox_until_answered(
    api: FastAPI, settings: Settings
) -> None:
    async with (
        await temporal_server.start_time_skipping(data_converter=pydantic_data_converter) as env,
        httpx.AsyncClient(  # with the local credential, as the workers' client
            transport=httpx.ASGITransport(app=api), base_url=BASE, headers=auth_headers(settings)
        ) as client,
    ):
        api.state.temporal = TemporalStub(env.client)
        control = ControlActivities(BASE, client)
        gates = GateActivities(BASE, client)
        notify = NotifyActivities(BASE, client)
        activities = [
            control.record_run_started,
            control.record_run_finished,
            gates.record_gate_opened,
            gates.record_gate_answered,
            notify.notify,
            TaskStatusActivities(Settings()).report_status,  # no project checkout: skipped
        ]
        body = {"workflow_id": WF_ID, "project": "acme", "task_key": "gh:acme/widget#902", "workflow_type": "gated"}
        run_id = (await client.post("/api/v1/run-records", json=body)).json()["id"]
        task = Task(key="gh:acme/widget#902", id="M9-02", title="Gate it")
        run_input = RunInput(run_id=run_id, project="acme", task=task, run_url="http://ui.test/run")
        async with (
            Worker(env.client, task_queue=QUEUE, workflows=[Gated], workflow_runner=UnsandboxedWorkflowRunner()),
            Worker(env.client, task_queue=CONTROL_QUEUE, activities=activities),
        ):
            handle = await env.client.start_workflow(Gated.run, run_input, id=WF_ID, task_queue=QUEUE)
            await _until_waiting(client, run_id)

            (waiting,) = (await client.get("/api/v1/notifications")).json()["items"]  # the inbox
            assert waiting["notification_type"] == "gate_waiting"
            assert waiting["title"] == "Gate it needs your decision"
            assert waiting["link"] == "http://ui.test/run"

            answer = {"decision": "reject", "note": ""}
            answered = await client.post(f"/api/v1/runs/{run_id}/gates/needs_human-1", json=answer)
            assert answered.status_code == HTTPStatus.OK, answered.text
            result = await handle.result(rpc_timeout=None)
        assert result.outcome == RunOutcome.NEEDS_HUMAN

        ended, held = (await client.get("/api/v1/notifications")).json()["items"]  # the inbox, newest first
        assert (ended["notification_type"], ended["dedupe_key"]) == (
            "run_failed",
            f"{run_id}:run_failed",
        )  # the framework's
        assert (held["notification_type"], held["dedupe_key"]) == (
            "task_held",
            f"{run_id}:held",
        )  # needs_human holds the task
        (notification,) = (await client.get("/api/v1/notifications", params={"resolved": "true"})).json()["items"]
        assert notification["dedupe_key"] == f"{run_id}:gate:needs_human-1"  # answered: resolved
