"""`POST /api/v1/runs` by a project's member: Run now, never a factory-only field or another project's task."""

# ruff: noqa: F811 - fixtures imported from run_start_env by name

from http import HTTPStatus
from typing import Any

import pytest
from fact.core.models import Run
from fastapi import FastAPI
from run_start_env import app, settings, with_role  # noqa: F401 - fixtures
from sqlalchemy import select
from task_repo import PROJECT


async def _runs(app: FastAPI) -> list[str]:
    async with app.state.sessions() as session:
        return list(await session.scalars(select(Run.id)))


@pytest.mark.parametrize(
    "field", [{"override_deps": True}, {"scheduled": True}, {"handoff": False}, {"restart_of": "r1"}]
)
async def test_a_member_may_not_set_a_field_only_the_factory_sets(app: FastAPI, field: dict[str, Any]) -> None:
    async with await with_role(app, "ada", "member") as member:
        response = await member.post("/api/v1/runs", json={"task_key": "gh:acme/app#6", "project": PROJECT, **field})
    assert response.status_code == HTTPStatus.FORBIDDEN, response.text
    assert next(iter(field)) in response.json()["detail"]  # refused for the field, not for their role
    assert await _runs(app) == []


@pytest.mark.parametrize(
    "body",
    [
        {"task_key": "gh:acme/broken#1", "project": PROJECT},  # their project's task source has no such task
        {"task_key": "gh:acme/app#6"},  # no project, none in the mirror: searching every project is an operator's
    ],
)
async def test_a_member_starts_no_task_outside_their_project(app: FastAPI, body: dict[str, str]) -> None:
    async with await with_role(app, "ada", "member") as member:
        response = await member.post("/api/v1/runs", json=body)
    assert response.status_code == HTTPStatus.NOT_FOUND, response.text
    assert await _runs(app) == []
