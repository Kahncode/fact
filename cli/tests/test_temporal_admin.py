"""
What the CLI changes in a real Temporal dev server: the namespace retention, and drained versions deleted.

Needs the `temporal` CLI (dev server): the time-skipping test server has no Worker Deployment Versioning.
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
import temporal_server
from fact.cli import temporal_admin
from fact.cli.dev_commands import temporal_endpoint
from fact.cli.temporal_admin import fact_schedules  # the real one: `conftest.py` stands in for it in every test
from fact.core import version_drainage
from fact.core.activity_contract import workflow_queue
from fact.core.settings import Settings
from fact.core.temporal_namespaces import project_namespace
from temporalio.api.workflowservice.v1 import DescribeNamespaceRequest
from temporalio.client import Schedule, ScheduleActionStartWorkflow, ScheduleSpec
from temporalio.testing import WorkflowEnvironment
from versioned_workflow import FAST_DRAINAGE, make_current, until, worker

PROJECT = "clean"
NAMESPACE = project_namespace(PROJECT)  # where the project's versions are
# a stopped worker counts as a poller for minutes by default, and Temporal refuses to delete its version meanwhile
FAST_POLLERS = ["--dynamic-config-value", 'matching.PollerHistoryTTL="1s"']


@pytest.fixture
async def env() -> AsyncIterator[WorkflowEnvironment]:
    started = await temporal_server.start_local(
        namespace=NAMESPACE, dev_server_extra_args=[*FAST_DRAINAGE, *FAST_POLLERS]
    )
    async with started:
        yield started


def _settings(env: WorkflowEnvironment, **temporal: object) -> Settings:
    return Settings(temporal={"address": env.client.service_client.config.target_host, **temporal})


async def test_fact_dev_sets_the_namespace_retention(env: WorkflowEnvironment) -> None:
    settings = _settings(env, retention_days=7)
    setter = temporal_admin.NamespaceRetention(settings, temporal_endpoint(settings), log=lambda _line: None)

    await asyncio.to_thread(setter)

    assert setter.done
    described = await env.client.workflow_service.describe_namespace(
        DescribeNamespaceRequest(namespace=settings.temporal.namespace)
    )
    assert described.config.workflow_execution_retention_ttl.ToTimedelta() == timedelta(days=7)


async def test_a_drained_version_is_deleted_and_the_current_one_refused(env: WorkflowEnvironment) -> None:
    settings = _settings(env)
    queue = workflow_queue(PROJECT)
    async with worker(env.client, queue, "old"):
        await make_current(env.client, queue, "old")
    async with worker(env.client, queue, "new"):
        await make_current(env.client, queue, "new")
    versions = [(queue, "old"), (queue, "new"), (queue, "never")]

    async def deleted() -> bool:
        errors = await asyncio.to_thread(temporal_admin.delete_versions, settings, versions)
        return errors.keys() == {(queue, "new")}  # the current version stays; one never polled counts as gone

    await until(deleted)  # once Temporal sees `old` drained and without pollers


class _SilentOnce:
    """A Temporal that just started: it never answers the first delete, and answers the next."""

    def __init__(self) -> None:
        self.calls = 0
        self.namespace = NAMESPACE
        self.workflow_service = self

    async def delete_worker_deployment_version(self, _request: object) -> None:
        self.calls += 1
        if self.calls == 1:
            await asyncio.Event().wait()


async def test_a_scheduled_task_s_schedule_is_found_in_its_project_s_namespace_and_deleted(
    env: WorkflowEnvironment,
) -> None:
    settings = _settings(env)  # connected in `default`, where no project's Schedules are
    action = ScheduleActionStartWorkflow("fire_schedule", id="fire", task_queue="builtin-clean")
    for schedule_id in ("fact-schedule-nightly", "someone-else"):
        await env.client.create_schedule(schedule_id, Schedule(action=action, spec=ScheduleSpec()))
    found = [(NAMESPACE, "fact-schedule-nightly")]
    async with asyncio.timeout(20):  # the server lists a Schedule shortly after its creation
        while await asyncio.to_thread(fact_schedules, settings) != found:  # noqa: ASYNC110 - server state
            await asyncio.sleep(0.1)

    assert await asyncio.to_thread(temporal_admin.delete_schedule, settings, *found[0]) is None

    async with asyncio.timeout(20):
        while await asyncio.to_thread(fact_schedules, settings):  # noqa: ASYNC110 - server state
            await asyncio.sleep(0.1)


async def test_a_delete_temporal_never_answers_is_asked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(temporal_admin, "DELETE_TRY_S", 0.01)
    monkeypatch.setattr(version_drainage, "RETRY_S", 0)
    silent = _SilentOnce()

    async with asyncio.timeout(10):
        assert await temporal_admin._delete(silent, ("wf-x", "b")) is None  # noqa: SLF001
    assert silent.calls > 1
