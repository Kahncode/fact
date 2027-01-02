"""Insights at their edges: an empty period, refused projects and periods, and the project a built-in run counts toward."""

from decimal import Decimal
from http import HTTPStatus

import pytest
from fact.core.models import Project
from fastapi import FastAPI
from httpx import AsyncClient
from insights_env import WEEK, _run, _step, today  # noqa: F401 - the clock
from sqlalchemy import select


async def test_an_empty_period_has_no_shares_and_every_day(client: AsyncClient) -> None:
    response = await client.get("/api/v1/projects/fact/insights", params=WEEK)
    body = response.json()
    assert (len(body["days"]), body["cost_per_task_usd"], body["needed_person_share"], body["auto_merged_share"]) == (
        7,
        None,
        None,
        None,
    )


@pytest.mark.parametrize(
    ("path", "params", "expected"),
    [
        ("/api/v1/projects/nope/insights", {}, HTTPStatus.NOT_FOUND),
        ("/api/v1/projects/nope/workflows/task/insights", {}, HTTPStatus.NOT_FOUND),
        ("/api/v1/projects/fact/insights", {"days": "8"}, HTTPStatus.UNPROCESSABLE_ENTITY),
        ("/api/v1/projects/fact/workflows/task/insights", {"days": "8"}, HTTPStatus.UNPROCESSABLE_ENTITY),
    ],
)
async def test_unknown_project_and_bad_period_are_refused(
    client: AsyncClient, path: str, params: dict[str, str], expected: HTTPStatus
) -> None:
    assert (await client.get(path, params=params)).status_code == expected


async def test_a_built_in_run_counts_toward_its_project_and_no_other(app: FastAPI, client: AsyncClient) -> None:
    async with app.state.sessions() as session:  # a built-in workflow's run, the project's own
        fact = await session.scalar(select(Project.id).where(Project.name == "fact"))
        session.add(_run("e1", 2, "0.5", outcome="succeeded", project_id=fact, built_in=True))
        session.add(_step("e1", "edit", 60, "0.5", hour=24))
        await session.commit()

    edited = (await client.get("/api/v1/projects/fact/insights", params=WEEK)).json()
    elsewhere = (await client.get("/api/v1/projects/remote/insights", params=WEEK)).json()

    assert (edited["runs"], Decimal(edited["cost_usd"])) == (1, Decimal("0.5"))
    assert [Decimal(d["cost_usd"]) for d in edited["cost_days"][-3:]] == [Decimal(0), Decimal("0.5"), Decimal(0)]
    assert elsewhere["runs"] == 0
