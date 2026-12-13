"""A workflow's versions, headline numbers, time per day and the `version` filter (`fact.api.insight_workflow`)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from http import HTTPStatus
from typing import Any

import pytest
from fact.core.models import Project, Run, Step
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

URL = "/api/v1/projects/fact/workflows/task/insights"
WINDOW = {"from": "2026-01-10T00:00:00Z", "to": "2026-01-13T00:00:00Z"}
HOUR = 3600.0


def _stage(stage_id: str, label: str, executor: str, loops_to: str | None = None) -> dict[str, Any]:
    return {"id": stage_id, "label": label, "executor": executor, "loops_to": loops_to}


V1 = [_stage("implement", "Implement", "agent"), _stage("checks", "Checks", "shell", "implement")]
V1_RELABELLED = [_stage("implement", "Write code", "agent"), _stage("checks", "Test", "shell", "implement")]
V2 = [*V1, _stage("review", "Review", "agent")]
V3 = [V2[0], _stage("checks", "Checks", "shell"), V2[2]]  # checks no longer loops
V4 = [*V3[:2], _stage("review", "Review", "gate")]  # review now a gate


def _at(day: int, hour: float = 9) -> datetime:
    return datetime(2026, 1, day, tzinfo=UTC) + timedelta(hours=hour)


def _run(
    name: str,
    day: int,
    manifest: list[dict[str, Any]],
    hours: float | None = None,
    **fields: Any,  # noqa: ANN401
) -> Run:
    """Make a run created and started at 9:00 on `day`, ended `hours` later (None: still running)."""
    start = _at(day)
    values: dict[str, Any] = {"status": "finished", "outcome": "succeeded"} | fields
    if hours is None:
        values |= {"status": "running", "outcome": None}
    ended = start + timedelta(hours=hours) if hours is not None else None
    cost = Decimal(values.pop("cost", "0"))
    return Run(
        id=name,
        workflow_id=name,
        workflow_type="task",
        task_key=f"task:{name}",
        created_at=start,
        started_at=start,
        ended_at=ended,
        manifest=manifest,
        cost_usd=cost,
        **values,
    )


def _steps(run: str, day: int, stage: str, *seconds: float) -> list[Step]:
    """One finished step per attempt of `stage`, each running for its `seconds`."""
    start = _at(day)
    return [
        Step(
            run_id=run,
            stage_id=stage,
            executor="agent",
            attempt=n,
            status="finished",
            outcome="passed",
            started_at=start,
            ended_at=start + timedelta(seconds=s),
        )
        for n, s in enumerate(seconds, start=1)
    ]


@pytest.fixture
async def seeded(app: FastAPI) -> None:
    """
    Seed runs of `task` over four versions, the window being 10 to 12 January.

    `a` (1 Jan) and `p` (8 Jan, ended 10 Jan at 1:00) are v1 before the window, `p` in the previous one; in the window
    w1 is v1 with other labels, w2 (failed) and w3 (a cost unknown) v2, w4 (running) v3, w5 v4.
    """
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project.id).where(Project.name == "fact"))
        runs = [
            _run("a", 1, V1, 1),
            _run("p", 8, V1, 40, machine_seconds=100, cost="2"),
            _run("w1", 10, V1_RELABELLED, 1, machine_seconds=300, human_wait_seconds=600, cost="1"),
            _run("w2", 11, V2, 2, outcome="failed", machine_seconds=500, cost="3"),
            _run("w3", 11, V2, 1, machine_seconds=300, human_wait_seconds=1800, cost_unknown_steps=1),
            _run("w4", 12, V3),
            _run("w5", 12, V4, 1, machine_seconds=100, cost="2"),
        ]
        for run in runs:
            run.project_id = project
        session.add_all(runs)
        await session.flush()
        session.add_all(
            [
                *_steps("p", 8, "implement", 100),
                *_steps("w1", 10, "implement", 100, 50),
                *_steps("w1", 10, "checks", 150),
                *_steps("w2", 11, "implement", 200),
                *_steps("w2", 11, "checks", 100),
                *_steps("w2", 11, "review", 200),
                *_steps("w3", 11, "implement", 100),
                *_steps("w3", 11, "checks", 50, 50, 50, 50),
            ]
        )
        await session.commit()


async def _get(client: AsyncClient, **params: Any) -> dict[str, Any]:  # noqa: ANN401
    response = await client.get(URL, params=WINDOW | params)
    assert response.status_code == HTTPStatus.OK, response.text
    return response.json()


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
    assert (v2["median_total_seconds"], v2["attempts_per_stage"]) == (1.5 * HOUR, 8 / 5)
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


def _spread(found: dict[str, float] | None) -> tuple[float, float, float] | None:
    return (found["p25"], found["median"], found["p75"]) if found else None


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
async def test_cost_per_day_leaves_an_unknown_cost_out_of_the_spread_and_counts_it(client: AsyncClient) -> None:
    days = [
        (d["day"], _spread(d["cost_usd"]), d["cost_runs"], d["cost_unknown_runs"])
        for d in (await _get(client))["time_days"]
    ]

    assert days == [
        ("2026-01-10", (1.25, 1.5, 1.75), 2, 0),  # p and w1
        ("2026-01-11", (3.0, 3.0, 3.0), 1, 1),  # w2; w3's cost is unknown, never 0
        ("2026-01-12", (2.0, 2.0, 2.0), 1, 0),  # w5; w4 still runs
    ]


async def test_cost_runs_counts_only_the_finished_runs_of_known_cost(app: FastAPI, client: AsyncClient) -> None:
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project.id).where(Project.name == "fact"))
        runs = [
            _run("known", 10, V1, 1, cost="1"),
            _run("unknown", 10, V1, 2, cost="4", cost_unknown_steps=1),
            _run("unfinished", 10, V1, 3, cost="2", status="waiting", outcome=None),  # an end, but not finished
            _run("running", 10, V1),
        ]
        for run in runs:
            run.project_id = project
        session.add_all(runs)
        await session.commit()

    day = (await _get(client))["time_days"][0]

    assert (day["runs"], day["cost_runs"], day["cost_unknown_runs"], _spread(day["cost_usd"])) == (
        3,
        1,
        1,
        (1.0, 1.0, 1.0),
    )


def _costly(run: str, day: int, *costs: str | None) -> list[Step]:
    """One finished agent step of `implement` per cost, None one that reported none."""
    steps = _steps(run, day, "implement", *[60] * len(costs))
    for step, cost in zip(steps, costs, strict=True):
        step.harness, step.cost_usd = "claude", Decimal(cost) if cost is not None else None
    return steps


async def test_a_stages_cost_per_day_adds_its_attempts_and_counts_unknown_runs_apart(
    app: FastAPI, client: AsyncClient
) -> None:
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project.id).where(Project.name == "fact"))
        runs = [_run("p", 8, V1, 1), _run("x1", 10, V1, 1), _run("x2", 10, V1, 1), _run("x3", 10, V1, 1)]
        for run in runs:
            run.project_id = project
        session.add_all(runs)
        await session.flush()
        session.add_all(
            [
                *_costly("p", 8, "4"),
                *_costly("x1", 10, "1", "0.5"),
                *_costly("x2", 10, "3"),
                *_costly("x3", 10, "2", None),  # one attempt reported no cost: the run's stage cost is unknown
            ]
        )
        await session.commit()

    implement = (await _get(client))["stages"][0]

    days = [(d["runs"], _spread(d["cost_usd"]), d["cost_unknown_runs"]) for d in implement["days"]]
    assert days == [(3, (1.875, 2.25, 2.625), 1), (0, None, 0), (0, None, 0)]
    assert implement["previous_cost_per_run_usd"] == "4.000000"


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
