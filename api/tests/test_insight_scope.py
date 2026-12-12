"""Insights at their edges: an empty window, refused projects and windows, and the project an AI edit counts toward."""

from decimal import Decimal
from http import HTTPStatus

import pytest
from fact.core.models import Project
from fastapi import FastAPI
from httpx import AsyncClient
from insights_env import WINDOW, _run, _step
from sqlalchemy import select


async def test_an_empty_window_has_no_shares_and_every_day(client: AsyncClient) -> None:
    response = await client.get("/api/v1/projects/fact/insights", params=WINDOW)
    body = response.json()
    assert (len(body["days"]), body["cost_per_task_usd"], body["needed_person_share"], body["auto_merged_share"]) == (
        3,
        None,
        None,
        None,
    )


@pytest.mark.parametrize(
    ("path", "params", "expected"),
    [
        ("/api/v1/projects/nope/insights", {}, HTTPStatus.NOT_FOUND),
        ("/api/v1/projects/nope/workflows/task/insights", {}, HTTPStatus.NOT_FOUND),
        (
            "/api/v1/projects/fact/insights",
            {"from": WINDOW["to"], "to": WINDOW["from"]},
            HTTPStatus.UNPROCESSABLE_ENTITY,
        ),
        ("/api/v1/projects/fact/insights", {"from": "2024-01-01T00:00:00Z"}, HTTPStatus.UNPROCESSABLE_ENTITY),
    ],
)
async def test_unknown_project_and_bad_window_are_refused(
    client: AsyncClient, path: str, params: dict[str, str], expected: HTTPStatus
) -> None:
    assert (await client.get(path, params=params)).status_code == expected


async def test_an_ai_edit_counts_toward_the_project_it_edits_and_not_the_factory(
    app: FastAPI, client: AsyncClient
) -> None:
    async with app.state.sessions() as session:
        fact = await session.scalar(select(Project.id).where(Project.name == "fact"))
        factory = await session.scalar(select(Project.id).where(Project.name == "_factory"))
        session.add(_run("e1", 2, "0.5", outcome="succeeded", project_id=factory, for_project_id=fact))
        session.add(_step("e1", "edit", 60, "0.5", hour=24))
        await session.commit()

    edited = (await client.get("/api/v1/projects/fact/insights", params=WINDOW)).json()
    factory_insights = (await client.get("/api/v1/projects/_factory/insights", params=WINDOW)).json()

    assert (edited["runs"], Decimal(edited["cost_usd"])) == (1, Decimal("0.5"))
    assert [Decimal(d["cost_usd"]) for d in edited["cost_days"]] == [Decimal(0), Decimal("0.5"), Decimal(0)]
    assert factory_insights["runs"] == 0
