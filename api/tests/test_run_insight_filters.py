"""`GET /api/v1/runs` with the filters and sorts Insights drills down with."""

from datetime import timedelta
from decimal import Decimal
from http import HTTPStatus
from typing import Any

import pytest
from fact.core.models import Project, Run, RunOutputRow, Step
from fastapi import FastAPI
from httpx import AsyncClient
from run_list_env import T0, _ids
from sqlalchemy import select

MANIFEST_V1 = [{"id": "implement", "executor": "agent"}, {"id": "label_prs", "executor": "github"}]
MANIFEST_V2 = [*MANIFEST_V1, {"id": "checks", "executor": "shell"}]


def _step(run: str, stage: str, hour: int, attempt: int = 1, **fields: Any) -> Step:  # noqa: ANN401
    values = {"executor": "agent", "status": "finished", "outcome": "passed"} | fields
    at = T0 + timedelta(hours=hour)
    return Step(run_id=run, stage_id=stage, attempt=attempt, started_at=at, ended_at=at, **values)


def _change_set(run: str, route: str, review: str) -> list[Any]:
    """Return a change set classify routed `route` (never read) that merged as `review`."""
    classified = {"classification": {"route": route}}
    data = {"prs": [], "merge_review": review}
    return [
        _step(run, "label_prs", 1, executor="github", outputs=classified),
        RunOutputRow(run_id=run, key="change_set", output_type="change_set", state="merged", data=data),
    ]


@pytest.fixture
async def drill(app: FastAPI) -> None:
    """
    Make runs `m` (oldest) to `r` that Insights tells apart.

    `m` merged auto (classify routed it to review: `merge_all` merged it unreviewed), `h` merged after review with implement retried, `f` failed at checks after three attempts, `g`
    answered a gate, `r` still running. `m` and `h` run version 1 of `task`, the others version 2.
    """
    runs = {
        "m": {"cost_usd": Decimal(3), "minutes": 10, "manifest": MANIFEST_V1},
        "h": {"cost_usd": Decimal(1), "minutes": 30, "manifest": MANIFEST_V1},
        "f": {"cost_usd": Decimal(2), "minutes": 5, "outcome": "failed"},
        "g": {"minutes": None},
        "r": {"status": "running", "outcome": None, "minutes": None},
    }
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project.id).where(Project.name == "fact"))
        for hours, (name, fields) in enumerate(runs.items()):
            minutes = fields.pop("minutes")
            values = {"status": "finished", "outcome": "succeeded", "manifest": MANIFEST_V2} | fields
            created = T0 + timedelta(hours=hours)
            ended = {"started_at": created, "ended_at": created + timedelta(minutes=minutes)} if minutes else {}
            session.add(
                Run(
                    id=name,
                    workflow_id=name,
                    project_id=project,
                    task_key=f"task:{name}",
                    workflow_type="task",
                    created_at=created,
                    **values,
                    **ended,
                )
            )
        await session.flush()
        session.add_all(
            [
                _step("m", "implement", 0),
                *_change_set("m", "human_review", "auto_merged"),
                _step("h", "implement", 0),
                _step("h", "implement", 0, attempt=2),
                *_change_set("h", "human_review", "human_review"),
                _step("f", "implement", 0),
                *(_step("f", "checks", n, attempt=n, executor="shell", outcome="failed_checks") for n in (1, 2, 3)),
                _step("g", "approve", 0, executor="gate"),
                _step("r", "implement", 0, status="running", outcome=None),
            ]
        )
        await session.commit()


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"workflow_type": "task", "version": 1, "project": "fact"}, ["h", "m"]),
        ({"workflow_type": "task", "version": 2, "project": "fact"}, ["f", "g", "r"]),
        ({"stage": "checks"}, ["f"]),
        ({"stage": "implement"}, ["f", "h", "m", "r"]),
        ({"stage": "implement", "attempts": 2}, ["h"]),
        ({"stage": "implement", "min_attempts": 2}, ["h"]),
        ({"stage": "checks", "min_attempts": 2, "max_attempts": 3}, ["f"]),
        ({"stage": "checks", "max_attempts": 2}, []),
        ({"failed_stage": "checks"}, ["f"]),
        ({"failed_stage": "implement"}, []),
        ({"needed_person": "true"}, ["g", "h"]),
        ({"needed_person": "false"}, ["f", "m"]),
        ({"merge": "auto_merged"}, ["m"]),
        ({"merge": "human_review"}, ["h"]),
        ({"bucket": "auto_merged"}, ["m"]),
        ({"bucket": "human_review"}, ["h"]),
        ({"bucket": "failed"}, ["f"]),
        ({"bucket": "other"}, ["g", "r"]),
    ],
)
@pytest.mark.usefixtures("drill")
async def test_each_insights_filter_narrows_the_list(
    client: AsyncClient, params: dict[str, Any], expected: list[str]
) -> None:
    assert sorted(await _ids(client, **params)) == expected


@pytest.mark.parametrize(
    ("sort", "expected"),
    [
        ("cost", ["m", "f", "h", "r", "g"]),  # the most expensive first, then the newest
        ("duration", ["h", "m", "f", "r", "g"]),  # the longest first, the runs without a duration last
        ("newest", ["r", "g", "f", "h", "m"]),  # active first, as without
    ],
)
@pytest.mark.usefixtures("drill")
async def test_sort_puts_the_most_expensive_or_the_slowest_first(
    client: AsyncClient, sort: str, expected: list[str]
) -> None:
    assert await _ids(client, sort=sort) == expected


@pytest.mark.usefixtures("drill")
async def test_the_total_counts_every_page_on_both_routes(client: AsyncClient) -> None:
    for path in ("/api/v1/runs", "/api/v1/projects/fact/runs"):
        response = await client.get(path, params={"stage": "implement", "limit": 1})
        assert (len(response.json()), response.headers["X-Total-Count"]) == (1, "4")


@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("/api/v1/runs", {"attempts": 2}),  # attempts count at a stage
        ("/api/v1/projects/fact/runs", {"min_attempts": 2}),
        ("/api/v1/projects/fact/runs", {"version": 1}),  # a version is one workflow's
        ("/api/v1/runs", {"version": 1, "workflow_type": "task"}),  # in one project
        ("/api/v1/runs", {"bucket": "merged"}),
        ("/api/v1/runs", {"merged_by": "someone"}),
    ],
)
async def test_a_filter_without_what_it_needs_is_refused(
    client: AsyncClient, path: str, params: dict[str, Any]
) -> None:
    assert (await client.get(path, params=params)).status_code == HTTPStatus.UNPROCESSABLE_ENTITY
