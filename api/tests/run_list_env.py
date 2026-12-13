"""Shared by the `GET /api/v1/runs` tests: the runs' base time and reading the listed workflow ids."""

from datetime import UTC, datetime
from http import HTTPStatus
from typing import Any

from httpx import AsyncClient

T0 = datetime(2026, 1, 1, tzinfo=UTC)


async def _ids(client: AsyncClient, **params: Any) -> list[str]:  # noqa: ANN401
    response = await client.get("/api/v1/runs", params=params)
    assert response.status_code == HTTPStatus.OK, response.text
    return [r["workflow_id"] for r in response.json()]
