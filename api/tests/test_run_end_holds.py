"""
A run's end that holds or closes its task does so before the task is free: no scheduler pass starts it in between.

acme's issues on a pool of one slot: the run of #4, first in start order, ends while #5 waits.
"""

import json
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import temporal_server
from fact.api import stopped_run
from fact.api.scheduler import start_next, start_ready
from fact.api.sync.budget import Deadline
from fact.api.sync.full_pass import sync_and_start
from fact.api.sync.run import sync_pass
from fact.core.activity_contract import CONTROL_QUEUE, WRITE_HANDOFF
from fact.core.activity_inputs import HandoffInput, ReportStatusInput
from fact.core.enums import RunOutcome
from fact.core.models import Run
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.tasks import TaskSource
from fact.core.types import RunInput, RunResult
from fact.sdk import Workflow, workflow
from fact.worker.activities.control import ControlActivities
from fact.worker.activities.notify import NotifyActivities
from fact.worker.activities.task_status import TaskStatusActivities
from fact.worker.registry import StaticRegistry
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import FakeApp, MirrorGitHub
from scheduler_env import Closed, FakeTemporal, connect_runner, write_config
from sqlalchemy import update
from task_repo import PROJECT
from temporalio import activity
from temporalio.client import WorkflowExecutionStatus
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

BASE, QUEUE = "http://test", "wf-ends"
NEEDS_HUMAN = "fact:needs-human"
FIRST, AGAIN, NEXT = "run-gh-acme-app-4-1", "run-gh-acme-app-4-2", "run-gh-acme-app-5-1"


@workflow("ends_as_told")
class EndsAsTold(Workflow):
    """Ends with the outcome its task's title names."""

    async def steps(self) -> RunResult:
        return RunResult(outcome=RunOutcome(self.input.task.title), summary="told so")


@activity.defn(name=WRITE_HANDOFF)
async def write_handoff(spec: HandoffInput) -> str:
    return f"runs/{spec.run_id}/handoff.md"


@pytest.fixture(scope="module")
async def env() -> AsyncIterator[WorkflowEnvironment]:
    async with await temporal_server.start_time_skipping(data_converter=pydantic_data_converter) as e:
        yield e


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, checkout, pool_cap=1)))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def temporal(app: FastAPI, acme_app: FakeApp) -> FakeTemporal:
    """#4's run is going, in the pool's only slot."""
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))  # type: ignore[arg-type]
    app.state.temporal = FakeTemporal()
    await connect_runner(app.state)
    await start_next(app.state, PROJECT)
    assert app.state.temporal.started == [FIRST]
    return app.state.temporal


@pytest.fixture
def refused_labels(acme_github: MirrorGitHub, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """GitHub fails the first write of the hold's label; the paths it failed."""
    refused: list[str] = []
    handle = acme_github.handle

    def failing_once(request: httpx.Request) -> httpx.Response:
        adds_label = request.method == "POST" and request.url.path.endswith("/issues/4/labels")
        if adds_label and not refused and NEEDS_HUMAN in json.loads(request.content)["labels"]:
            refused.append(request.url.path)
            return httpx.Response(502, json={"message": "Bad Gateway"})
        return handle(request)

    monkeypatch.setattr(acme_github, "handle", failing_once)
    return refused


@pytest.fixture
def reports(client: AsyncClient, acme_app: FakeApp, checkout: Path) -> TaskStatusActivities:
    """Build it as a runner does: the project is the checkout of the version it serves, never read from the API."""
    github: Any = acme_app
    return TaskStatusActivities(None, client, StaticRegistry(), {PROJECT: checkout}, github=github)


async def _end(
    client: AsyncClient, env: WorkflowEnvironment, spec: RunInput, reports: TaskStatusActivities, outcome: RunOutcome
) -> None:
    """End the run with `outcome` through the SDK's lifecycle, the real activities and the API."""
    spec = spec.model_copy(update={"task": spec.task.model_copy(update={"title": outcome})})
    control = ControlActivities(BASE, client)
    activities = [
        control.record_run_started,
        control.record_run_finished,
        NotifyActivities(BASE, client).notify,
        reports.report_status,
        write_handoff,
    ]
    async with (
        Worker(env.client, task_queue=QUEUE, workflows=[EndsAsTold], workflow_runner=UnsandboxedWorkflowRunner()),
        Worker(env.client, task_queue=CONTROL_QUEUE, activities=activities),
    ):
        await env.client.execute_workflow(EndsAsTold.run, spec, id=f"{FIRST}-{outcome}", task_queue=QUEUE)


async def test_a_run_that_needs_a_person_leaves_its_task_held_though_the_label_failed_first(  # noqa: PLR0913, PLR0917 - fixtures
    client: AsyncClient,
    env: WorkflowEnvironment,
    temporal: FakeTemporal,
    reports: TaskStatusActivities,
    acme_github: MirrorGitHub,
    refused_labels: list[str],
) -> None:
    spec = temporal.inputs[FIRST][1]
    assert isinstance(spec, RunInput)

    await _end(client, env, spec, reports, RunOutcome.NEEDS_HUMAN)

    assert len(refused_labels) == 1
    assert NEEDS_HUMAN in acme_github.issues[4].labels
    assert temporal.started == [FIRST, NEXT]  # the freed slot went to the task that waited


async def test_a_run_that_found_nothing_to_do_never_has_its_task_started_again(
    client: AsyncClient,
    env: WorkflowEnvironment,
    temporal: FakeTemporal,
    reports: TaskStatusActivities,
    acme_github: MirrorGitHub,
) -> None:
    spec = temporal.inputs[FIRST][1]
    assert isinstance(spec, RunInput)

    await _end(client, env, spec, reports, RunOutcome.NOTHING_TO_DO)

    assert acme_github.issues[4].state == "closed"
    assert temporal.started == [FIRST, NEXT]  # its task was closed before the run freed it


async def test_a_run_that_failed_under_the_cap_frees_its_task_at_once(
    client: AsyncClient, env: WorkflowEnvironment, temporal: FakeTemporal, reports: TaskStatusActivities
) -> None:
    spec = temporal.inputs[FIRST][1]
    assert isinstance(spec, RunInput)

    await _end(client, env, spec, reports, RunOutcome.FAILED)

    assert temporal.started == [FIRST, AGAIN]  # retried: it is still first in start order


async def test_a_pass_while_a_terminated_runs_task_is_being_held_does_not_start_it(
    app: FastAPI, temporal: FakeTemporal, acme_github: MirrorGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with app.state.sessions() as session:
        await session.execute(update(Run).values(created_at=datetime.now(UTC) - timedelta(minutes=30)))
        await session.commit()
    temporal.closed[FIRST] = Closed(WorkflowExecutionStatus.TERMINATED, datetime(2026, 11, 29, 3, 0, tzinfo=UTC))
    report = stopped_run.report

    async def report_after_a_pass(source: TaskSource, spec: ReportStatusInput) -> None:
        await start_ready(app.state, PROJECT)  # as a runner's heartbeat would, before the label is written
        await report(source, spec)

    monkeypatch.setattr(stopped_run, "report", report_after_a_pass)

    await sync_and_start(app.state, None, Deadline(60))

    assert NEEDS_HUMAN in acme_github.issues[4].labels
    assert temporal.started == [FIRST, NEXT]
