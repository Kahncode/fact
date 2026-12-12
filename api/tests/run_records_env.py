"""Shared by the run record tests: a run to create and the request that creates it."""

from http import HTTPStatus
from typing import Any

from httpx import AsyncClient

RUN = {
    "workflow_id": "wf-1",
    "project": "fact",
    "task_key": "M1-03",
    "workflow_type": "task",
    "complexity": "standard",
    "worker_version": "0.1",
    "home_sha": "abc123",
}


async def _make_run(client: AsyncClient, **overrides: str) -> dict[str, Any]:
    response = await client.post("/api/v1/run-records", json={**RUN, **overrides})
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()
