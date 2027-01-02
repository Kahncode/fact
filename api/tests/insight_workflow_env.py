"""Shared by the workflow insights tests (`fact.api.insight_workflow`): seeded runs over four versions and the call."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from http import HTTPStatus
from typing import Any

import pytest
from fact.core.models import Project, Run, Step
from fastapi import FastAPI
from httpx import AsyncClient
from insights_env import set_now
from sqlalchemy import select

URL = "/api/v1/projects/fact/workflows/task/insights"
WEEK = {"days": 7}  # with `today`: 6 to 12 January
HOUR = 3600.0


@pytest.fixture(autouse=True)
def today(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make it 13 January, for the Insights routes."""
    set_now(monkeypatch, _at(13))


def _stage(stage_id: str, label: str, executor: str, loops_to: str | None = None) -> dict[str, Any]:
    graph = {
        "place": "main_path",
        "leaves_from": None,
        "returns_to": None,
        "description": f"Does {stage_id}.",
        "hidden_until_started": False,
    }
    return {"id": stage_id, "label": label, "executor": executor, "loops_to": loops_to} | graph


V1 = [_stage("implement", "Implement", "agent"), _stage("checks", "Checks", "shell", "implement")]
V1_RELABELLED = [_stage("implement", "Write code", "agent"), _stage("checks", "Test", "shell", "implement")]
V2 = [*V1, _stage("review", "Review", "agent")]
V3 = [V2[0], _stage("checks", "Checks", "shell"), V2[2]]  # checks no longer loops
V4 = [*V3[:2], _stage("review", "Review", "gate")]  # review now a gate


def _at(day: int, hour: float = 9) -> datetime:
    return datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=day - 1, hours=hour)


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
    Seed runs of `task` over four versions, the period being 6 to 12 January.

    `a` (1 Dec) and `p` (4 Jan, ended 6 Jan at 1:00) are v1 before the period, `p` in the previous one; in the period
    w1 is v1 with other labels, w2 (failed) and w3 (a cost unknown) v2, w4 (running) v3, w5 v4.
    """
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project.id).where(Project.name == "fact"))
        runs = [
            _run("a", -30, V1, 1),
            _run("p", 4, V1, 40, machine_seconds=100, cost="2"),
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
                *_steps("p", 4, "implement", 100),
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
    response = await client.get(URL, params=WEEK | params)
    assert response.status_code == HTTPStatus.OK, response.text
    return response.json()


def _spread(found: dict[str, float] | None) -> tuple[float, float, float] | None:
    return (found["p25"], found["median"], found["p75"]) if found else None
