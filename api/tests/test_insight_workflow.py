"""A workflow's versions, headline numbers, time per day and the `version` filter (`fact.api.insight_workflow`)."""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus

import pytest
from fact.core.models import Project
from fastapi import FastAPI
from httpx import AsyncClient
from insight_workflow_env import HOUR, URL, V1, V2, V3, V4, WINDOW, _get, _run, _spread, seeded  # noqa: F401 - fixtures
from sqlalchemy import select


def _ids(stages: list[dict[str, str]]) -> list[tuple[str, str]]:
    return [(s["id"], s["label"]) for s in stages]


@pytest.mark.usefixtures("seeded")
async def test_versions_are_stage_graph_shapes_numbered_over_the_whole_history(client: AsyncClient) -> None:
    versions = (await _get(client))["versions"]

    # labels alone keep v1; an added stage, a changed `loops_to` and a stage with another executor each make a new one
    rows = [(v["number"], v["current"], v["runs"], v["success_rate"]) for v in versions]
    assert rows == [(4, True, 1, 1.0), (3, False, 1, None), (2, False, 2, 0.5), (1, False, 1, 1.0)]
    v2, v1 = versions[2], versions[3]
    assert (_ids(v2["added"]), v2["removed"], v1["added"]) == ([("review", "Review")], [], [])
    assert (v2["median_machine_seconds"], v2["attempts_per_stage"]) == (400.0, 8 / 5)
    assert (v1["first_run_at"], v1["last_run_at"]) == ("2026-01-01T09:00:00Z", "2026-01-10T09:00:00Z")

    later = await _get(client, **{"from": "2026-01-11T00:00:00Z"})
    assert [v["number"] for v in later["versions"]] == [4, 3, 2]


@pytest.mark.usefixtures("seeded")
async def test_headline_compares_with_the_previous_window(client: AsyncClient) -> None:
    headline = (await _get(client))["headline"]

    previous = headline.pop("previous")
    # finished w1, w2, w3, w5; w3's cost is unknown, so not averaged
    assert headline == {
        "runs": 5,
        "success_rate": 0.75,
        "median_total_seconds": HOUR,
        "median_machine_seconds": 300.0,
        "cost_per_run_usd": "2.000000",
        "cost_unknown_runs": 1,
        "attempts_per_stage": pytest.approx(11 / 7),
    }
    assert (previous["runs"], previous["median_total_seconds"], previous["cost_per_run_usd"]) == (
        1,
        40 * HOUR,
        "2.000000",
    )


@pytest.mark.usefixtures("seeded")
async def test_time_per_day_counts_each_run_on_the_day_it_ended(client: AsyncClient) -> None:
    body = await _get(client)

    days = [
        (d["day"], d["runs"], _spread(d["total_seconds"]), _spread(d["machine_seconds"]), _spread(d["waiting_seconds"]))
        for d in body["time_days"]
    ]
    assert days == [
        ("2026-01-10", 2, (38700.0, 73800.0, 108900.0), (150.0, 200.0, 250.0), (150.0, 300.0, 450.0)),  # p and w1
        ("2026-01-11", 2, (4500.0, 5400.0, 6300.0), (350.0, 400.0, 450.0), (450.0, 900.0, 1350.0)),
        ("2026-01-12", 1, (HOUR, HOUR, HOUR), (100.0, 100.0, 100.0), (0.0, 0.0, 0.0)),  # w4 still runs
    ]
    implement = body["stages"][0]
    assert [_spread(d["seconds"]) for d in implement["days"]] == [(112.5, 125.0, 137.5), (125.0, 150.0, 175.0), None]
    # a day opens as many runs as it counts, `p` created before the window included
    for day in body["time_days"]:
        start = datetime.fromisoformat(day["day"]).replace(tzinfo=UTC)
        params = {
            "workflow_type": "task",
            "ended_since": start.isoformat(),
            "ended_until": (start + timedelta(days=1)).isoformat(),
        }
        response = await client.get("/api/v1/projects/fact/runs", params=params)
        assert int(response.headers["X-Total-Count"]) == day["runs"], day["day"]


@pytest.mark.usefixtures("seeded")
async def test_stages_count_runs_by_attempts_first_version_and_previous_time(client: AsyncClient) -> None:
    stages = (await _get(client))["stages"]

    rows = [
        (s["stage_id"], tuple(s["attempt_runs"].values()), s["first_version"], s["previous_machine_seconds_per_run"])
        for s in stages
    ]
    assert rows == [
        ("implement", (2, 1, 0, 0), 1, 100.0),
        ("checks", (2, 0, 0, 1), 1, None),
        ("review", (1, 0, 0, 0), 2, None),
    ]


@pytest.mark.usefixtures("seeded")
async def test_a_version_filters_headline_stages_and_manifest_but_not_the_days(client: AsyncClient) -> None:
    every = await _get(client)
    body = await _get(client, version=2)

    headline = body["headline"]
    assert (headline["runs"], headline["success_rate"], headline["cost_per_run_usd"]) == (2, 0.5, "3.000000")
    assert (headline["previous"]["runs"], headline["previous"]["attempts_per_stage"]) == (1, 1.5)  # w1, v1
    implement = body["stages"][0]
    assert (implement["runs"], implement["previous_machine_seconds_per_run"]) == (2, 150.0)
    assert implement["days"] == every["stages"][0]["days"]
    assert body["time_days"] == every["time_days"]
    assert body["manifest"] == V2
    assert (await _get(client, version=1))["headline"]["previous"] is None


@pytest.mark.usefixtures("seeded")
async def test_an_unknown_version_is_not_found(client: AsyncClient) -> None:
    response = await client.get(URL, params=WINDOW | {"version": 5})
    assert response.status_code == HTTPStatus.NOT_FOUND


async def test_runs_created_at_once_order_the_versions_by_id_and_one_without_a_shape_has_none(
    app: FastAPI, client: AsyncClient
) -> None:
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project.id).where(Project.name == "fact"))
        # `a` is as recorded before `manifest_shape` existed: the first and, by its id, `z` the newest run have none
        runs = [
            _run(name, 10, manifest, 1) for name, manifest in [("a", V3), ("b", V2), ("c", V1), ("d", V2), ("z", V3)]
        ]
        for run in runs:
            run.project_id = project
            if run.id in "az":
                run.manifest_shape = None
        session.add_all(runs)
        await session.commit()

    body = await _get(client)
    assert body["runs"] == len(runs)
    assert [(v["number"], v["runs"]) for v in body["versions"]] == [(2, 1), (1, 2)]  # `c` is v2, `b` and `d` v1
    assert body["manifest"] == V2  # `d`'s, the newest run with a version

    listed = {}
    for version in (1, 2, 3):
        params = {"project": "fact", "workflow_type": "task", "version": version}
        listed[version] = sorted(r["id"] for r in (await client.get("/api/v1/runs", params=params)).json())
    assert listed == {1: ["b", "d"], 2: ["c"], 3: []}
