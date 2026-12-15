"""
The factory's own Temporal worker, in the control worker: `fire_schedule` and its activity on `FACTORY_QUEUE`.

Unversioned (no deployment), so whichever control worker is current runs it and no upgrade drains it; only a control
worker that makes its versions current serves it (`control_role.py`), and only while it does: `serve_while_current`
stops it once a newer generation is recorded, so a superseded build never takes a factory task while it drains. `fire_scheduled_task` calls
`POST /api/v1/tasks/{key}/fire` with the worker's credential (`api_http`, a `service` one): the API marks the task due,
a fire while it is due changing nothing. A key the API does not know (its file deleted since) fails at once: the next
task sync deletes its Schedule.
"""

import asyncio
from collections.abc import Callable
from urllib.parse import quote

import httpx
from fact.core.activity_contract import FACTORY_QUEUE, FIRE_SCHEDULED_TASK
from fact.core.logging import get_logger
from fact.worker.factory_workflow import FireSchedule
from fact.worker.heartbeats import HeartbeatInterceptor
from fact.worker.loader import sandbox_runner
from fact.worker.request_ids import RequestIdInterceptor
from temporalio import activity
from temporalio.client import Client
from temporalio.exceptions import ApplicationError
from temporalio.worker import Worker

log = get_logger(__name__)

NOT_FOUND = 404


class FactoryActivities:
    def __init__(self, api_url: str, http: httpx.AsyncClient) -> None:
        self._base = api_url.rstrip("/") + "/api/v1"
        self._http = http

    @activity.defn(name=FIRE_SCHEDULED_TASK)
    async def fire_scheduled_task(self, key: str) -> None:
        response = await self._http.post(f"{self._base}/tasks/{quote(key, safe=':/')}/fire")
        if response.status_code == NOT_FOUND:
            log.warning("fire_unknown_task", key=key)
            msg = f"the API has no scheduled task {key}"
            raise ApplicationError(msg, non_retryable=True)
        response.raise_for_status()
        fired = response.json()
        log.info("scheduled_task_fired", key=key, due_since=fired.get("due_since"), ignored=fired.get("ignored", False))


def factory_worker(client: Client, api_url: str, http: httpx.AsyncClient) -> Worker:
    """Return the unversioned worker of the factory workflow and its activity."""
    return Worker(
        client,
        task_queue=FACTORY_QUEUE,
        workflows=[FireSchedule],
        workflow_runner=sandbox_runner(),
        activities=[FactoryActivities(api_url, http).fire_scheduled_task],
        interceptors=[RequestIdInterceptor(), HeartbeatInterceptor()],
    )


async def serve_while_current(worker: Worker, still_current: Callable[[], bool], poll_seconds: float) -> None:
    """Run `worker` until `still_current()` turns false (asked every `poll_seconds`) or the task is canceled."""
    async with worker:
        while True:  # a config round's cadence: the worker serves from its start, being current then
            await asyncio.sleep(poll_seconds)
            if not still_current():
                break
        log.info("factory_worker_stopped")  # a newer generation is current: its control worker fires the schedules
