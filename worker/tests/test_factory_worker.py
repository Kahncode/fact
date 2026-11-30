"""
`fire_schedule`: a triggered Schedule runs it on the factory queue, and its activity calls the API's fire route.

On the local dev server: the time-skipping server does not implement Schedules.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
from fact.core.activity_contract import FACTORY_QUEUE, FIRE_SCHEDULE
from fact.worker.factory_worker import factory_worker, serve_while_current
from temporalio.client import Client, Schedule, ScheduleActionStartWorkflow, ScheduleSpec, WorkflowFailureError
from temporalio.testing import WorkflowEnvironment

API = "http://api.test"
KEY = "fact:acme/nightly"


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
    async with await WorkflowEnvironment.start_local() as env:
        yield env.client


def _http(route: FireRoute) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(route.handle), headers={"authorization": "Bearer service"})


async def test_a_triggered_schedule_fires_the_task_through_the_api(client: Client) -> None:
    route = FireRoute()
    schedule = Schedule(
        action=ScheduleActionStartWorkflow(FIRE_SCHEDULE, KEY, id="fire-test", task_queue=FACTORY_QUEUE),
        spec=ScheduleSpec(cron_expressions=["0 3 * * *"], time_zone_name="UTC"),
    )
    async with _http(route) as http, factory_worker(client, API, http):
        handle = await client.create_schedule("fact-schedule-acme-nightly", schedule)
        await handle.trigger()  # as `temporal schedule trigger` does
        await asyncio.wait_for(route.fired.wait(), 30)

    assert route.calls == [("POST", "/api/v1/tasks/fact:acme/nightly/fire", "Bearer service")]


async def test_an_unknown_task_fails_the_fire_without_retrying(client: Client) -> None:
    route = FireRoute(status=404)
    async with _http(route) as http, factory_worker(client, API, http):
        with pytest.raises(WorkflowFailureError):
            await client.execute_workflow(FIRE_SCHEDULE, KEY, id=f"fire-{uuid.uuid4()}", task_queue=FACTORY_QUEUE)

    assert len(route.calls) == 1


async def test_the_factory_worker_stops_once_a_newer_generation_is_current(client: Client) -> None:
    answers = iter([True, False])  # still current for two rounds, then superseded
    async with _http(FireRoute()) as http:
        worker = factory_worker(client, API, http)
        await asyncio.wait_for(serve_while_current(worker, lambda: next(answers), 0.01), 30)

    assert worker.is_shutdown
