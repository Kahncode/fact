"""A workflow's cost per day, over its runs and per stage (`fact.api.insight_workflow`)."""

from decimal import Decimal

import pytest
from fact.core.models import Project, Step
from fastapi import FastAPI
from httpx import AsyncClient
from insight_workflow_env import V1, _get, _run, _spread, _steps, seeded, today  # noqa: F401 - fixtures
from sqlalchemy import select


@pytest.mark.usefixtures("seeded")
async def test_cost_per_day_leaves_an_unknown_cost_out_of_the_spread_and_counts_it(client: AsyncClient) -> None:
    days = [
        (d["day"], _spread(d["cost_usd"]), d["cost_runs"], d["cost_unknown_runs"])
        for d in (await _get(client))["time_days"][-3:]
    ]

    assert days == [
        ("2026-01-10", (1.0, 1.0, 1.0), 1, 0),  # w1
        ("2026-01-11", (3.0, 3.0, 3.0), 1, 1),  # w2; w3's cost is unknown, never 0
        ("2026-01-12", (2.0, 2.0, 2.0), 1, 0),  # w5; w4 still runs
    ]


async def test_cost_runs_counts_only_the_finished_runs_of_known_cost(app: FastAPI, client: AsyncClient) -> None:
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project.id).where(Project.name == "fact"))
        runs = [
            _run("known", 10, V1, 1, cost="1"),
            _run("unknown", 10, V1, 2, cost="4", cost_unknown_steps=1),
            _run("waiting", 10, V1, 3, cost="2", status="waiting", outcome=None),  # an end, but not finished
            _run("running", 10, V1),
        ]
        for run in runs:
            run.project_id = project
        session.add_all(runs)
        await session.commit()

    day = (await _get(client))["time_days"][-3]

    assert (day["runs"], day["cost_runs"], day["cost_unknown_runs"], _spread(day["cost_usd"])) == (
        2,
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
        runs = [_run("p", 4, V1, 1), _run("x1", 10, V1, 1), _run("x2", 10, V1, 1), _run("x3", 10, V1, 1)]
        for run in runs:
            run.project_id = project
        session.add_all(runs)
        await session.flush()
        session.add_all(
            [
                *_costly("p", 4, "4"),
                *_costly("x1", 10, "1", "0.5"),
                *_costly("x2", 10, "3"),
                *_costly("x3", 10, "2", None),  # one attempt reported no cost: the run's stage cost is unknown
            ]
        )
        await session.commit()

    implement = (await _get(client))["stages"][0]

    days = [(d["runs"], _spread(d["cost_usd"]), d["cost_unknown_runs"]) for d in implement["days"][-3:]]
    assert days == [(3, (1.875, 2.25, 2.625), 1), (0, None, 0), (0, None, 0)]
    assert implement["previous_cost_per_run_usd"] == "4.000000"
