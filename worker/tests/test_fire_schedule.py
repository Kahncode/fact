"""
`fire_schedule`: a triggered Schedule runs it on the project's built-in version, and its activity calls the fire route.

On the local dev server: the time-skipping server does not implement Schedules.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
import temporal_server
from fact.core.activity_contract import FIRE_SCHEDULE
from fact.core.builtin_workflows import builtin_queue
from fact.core.settings import Settings
from fact.core.version import VERSION
from fact.worker.generation import Served, make_current
from fact.worker.loader import ProjectWorkflows
from fact.worker.namespaces import TemporalClients, register_namespace
from fact.worker.run_github import ApiGitHub
from fact.worker.run_scope import RunScopedGitHub
from fact.worker.runners import LocalRunner
from fact.worker.version_activities import ControlCredentials
from fact.worker.version_workers import Machine, VersionWorkers
from temporalio.client import Client, Schedule, ScheduleActionStartWorkflow, ScheduleSpec, WorkflowFailureError

API = "http://api.test"
KEY = "fact:acme/nightly"
QUEUE = builtin_queue("acme")


class FireRoute:
    """The API's fire route: records each call, answers `status`."""

    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.calls: list[tuple[str, str, str | None]] = []
        self.fired = asyncio.Event()

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request.method, request.url.raw_path.decode(), request.headers.get("authorization")))
        self.fired.set()
        return httpx.Response(self.status, json={"key": KEY, "due_since": "2026-11-30T03:00:00Z", "coalesced": False})


@pytest.fixture
async def client() -> AsyncIterator[Client]:
    async with await temporal_server.start_local() as env:
        yield env.client


@asynccontextmanager
async def _served(client: Client, route: FireRoute) -> AsyncIterator[Client]:
    """Serve the built-in version of project acme as its runner does; yield the client of acme's namespace."""
    settings, clients = Settings(api_url=API), TemporalClients(client)
    await register_namespace(clients, settings.temporal, "acme")
    builtin = ProjectWorkflows("acme", "acme/home", "b" * 40, Path("builtin"), f"{VERSION}+t", (), built_in=True)
    headers = {"authorization": "Bearer pool"}  # the runner's own credential
    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(route.handle), headers=headers) as http,
        httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(500))) as scoped,
    ):
        tokens = ApiGitHub(scoped, API)
        control = ControlCredentials(scoped, RunScopedGitHub(tokens), tokens)  # a fire has no run: never used
        workers = VersionWorkers(clients, settings, http, LocalRunner(settings), Machine("pc", {}), control)
        async with workers.run(builtin):
            await make_current(clients, Served([builtin], current=True))
            yield clients.of("acme")


async def test_a_triggered_schedule_fires_the_task_through_the_api(client: Client) -> None:
    route = FireRoute()
    schedule = Schedule(
        action=ScheduleActionStartWorkflow(FIRE_SCHEDULE, KEY, id="fire-test", task_queue=QUEUE),
        spec=ScheduleSpec(cron_expressions=["0 3 * * *"], time_zone_name="UTC"),
    )
    async with _served(client, route) as acme:
        handle = await acme.create_schedule("fact-schedule-acme-nightly", schedule)
        await handle.trigger()  # as `temporal schedule trigger` does
        await asyncio.wait_for(route.fired.wait(), 30)

    assert route.calls == [("POST", "/api/v1/tasks/fact:acme/nightly/fire", "Bearer pool")]


async def test_an_unknown_task_fails_the_fire_without_retrying(client: Client) -> None:
    route = FireRoute(status=404)
    async with _served(client, route) as acme:
        with pytest.raises(WorkflowFailureError):
            await acme.execute_workflow(FIRE_SCHEDULE, KEY, id=f"fire-{uuid.uuid4()}", task_queue=QUEUE)

    assert len(route.calls) == 1
