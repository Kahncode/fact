"""`GET /api/v1/runs`: the Runs page's filters, active runs first then the newest, paging, and what a row shows."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from http import HTTPStatus
from typing import Any

import pytest
from fact.core.models import Project, Run, RunOutputRow, Step
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

T0 = datetime(2026, 1, 1, tzinfo=UTC)


async def _run(client: AsyncClient, name: str, **body: str) -> str:
    fields = {"workflow_id": name, "project": "fact", "task_key": f"task:{name}", "workflow_type": "task", **body}
    response = await client.post("/api/v1/run-records", json=fields)
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()["id"]


async def _patch(client: AsyncClient, run_id: str, **body: str) -> None:
    assert (await client.patch(f"/api/v1/runs/{run_id}", json=body)).status_code == HTTPStatus.OK


async def _created(app: FastAPI, ages: dict[str, int]) -> None:
    """Set each run's `created_at` to `T0` plus its age in hours."""
    async with app.state.sessions() as session:
        for run_id, hours in ages.items():
            (await session.get(Run, run_id)).created_at = T0 + timedelta(hours=hours)
        await session.commit()


async def _ids(client: AsyncClient, **params: Any) -> list[str]:  # noqa: ANN401
    response = await client.get("/api/v1/runs", params=params)
    assert response.status_code == HTTPStatus.OK, response.text
    return [r["workflow_id"] for r in response.json()]


@pytest.fixture
async def runs(client: AsyncClient, app: FastAPI) -> None:
    """Make runs `a` (oldest) to `d`, one differing from the others in each filtered field."""
    ids = {
        "a": await _run(client, "a"),
        "b": await _run(client, "b", project="remote", started_by="scheduler", trigger="scheduler"),
        "c": await _run(client, "c", workflow_type="plan"),
        "d": await _run(client, "d"),
    }
    await _patch(client, ids["a"], status="finished", outcome="failed")
    await _patch(client, ids["c"], status="finished", outcome="succeeded")
    await _patch(client, ids["d"], status="finished", outcome="succeeded")
    await _created(app, {ids[name]: hours for hours, name in enumerate("abcd")})


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"project": "remote"}, ["b"]),
        ({"status": "queued"}, ["b"]),
        ({"outcome": "succeeded"}, ["d", "c"]),
        ({"started_by": "scheduler"}, ["b"]),
        ({"workflow_type": "plan"}, ["c"]),
        ({"task_key": "task:c"}, ["c"]),
        ({"workflow_id": "a"}, ["a"]),
        ({"since": (T0 + timedelta(hours=1)).isoformat(), "until": (T0 + timedelta(hours=3)).isoformat()}, ["b", "c"]),
        ({"since": "2026-01-01T03:00:00+02:00"}, ["b", "d", "c"]),  # 01:00 UTC
        ({"project": "fact", "outcome": "succeeded", "workflow_type": "task"}, ["d"]),
    ],
)
@pytest.mark.usefixtures("runs")
async def test_each_filter_narrows_the_list(client: AsyncClient, params: dict[str, str], expected: list[str]) -> None:
    assert await _ids(client, **params) == expected


@pytest.mark.usefixtures("runs")
async def test_a_project_s_runs_are_its_own_with_the_same_filters(client: AsyncClient) -> None:
    response = await client.get("/api/v1/projects/fact/runs", params={"outcome": "succeeded", "project": "remote"})
    assert [r["workflow_id"] for r in response.json()] == ["d", "c"]  # the path's project, a `project` query ignored
    assert [r["workflow_id"] for r in (await client.get("/api/v1/projects/remote/runs")).json()] == ["b"]


async def test_several_workflow_types_match_any_of_them(client: AsyncClient) -> None:
    for name, workflow_type in (("a", "task"), ("b", "plan"), ("c", "review")):
        await _run(client, name, workflow_type=workflow_type)

    assert sorted(await _ids(client, workflow_type=["task", "plan"])) == ["a", "b"]


@pytest.mark.usefixtures("runs")
async def test_active_runs_come_first_then_the_newest(client: AsyncClient) -> None:
    assert await _ids(client) == ["b", "d", "c", "a"]


async def test_paging_walks_every_run_once_in_order(client: AsyncClient, app: FastAPI) -> None:
    names = [f"r{i}" for i in range(7)]
    ids = {name: await _run(client, name) for name in names}
    for name in names:
        await _patch(client, ids[name], status="running" if name in {"r1", "r4"} else "finished")
    await _created(app, {ids[name]: hours for hours, name in enumerate(names)})
    pages = [await _ids(client, limit=3, offset=offset) for offset in (0, 3, 6, 9)]
    assert pages == [["r4", "r1", "r6"], ["r5", "r3", "r2"], ["r0"], []]


async def test_a_row_shows_its_task_title_current_stage_and_how_its_prs_merged(
    client: AsyncClient, app: FastAPI
) -> None:
    run_id = await _run(client, "a")
    manifest = [
        {"id": "implement", "label": "Implement", "executor": "agent"},
        {"id": "label_prs", "label": "Label", "executor": "github"},
    ]
    await _patch(client, run_id, status="running", manifest=manifest)
    async with app.state.sessions() as session:
        task = MirroredTask(key="task:a", project="fact", title="Do the thing")
        session.add(task)
        await session.flush()
        (await session.get(Run, run_id)).task_id = task.id
        await session.commit()
    steps = f"/api/v1/runs/{run_id}/steps"
    label = (
        await client.post(steps, json={"stage_id": "label_prs", "executor": "github", "started_at": T0.isoformat()})
    ).json()
    classification = {"classification": {"route": "human_review", "reasons": ["api change"]}}
    ended = (T0 + timedelta(seconds=5)).isoformat()
    body = {"status": "finished", "outcome": "passed", "ended_at": ended, "outputs": classification}
    await client.patch(f"/api/v1/steps/{label['id']}", json=body)
    later = (T0 + timedelta(minutes=1)).isoformat()
    await client.post(steps, json={"stage_id": "implement", "executor": "agent", "attempt": 2, "started_at": later})
    pr = {"repo": "o/r", "number": 7, "url": "https://github.com/o/r/pull/7", "head_sha": "abc"}
    output = {"output_type": "change_set", "state": "open", "url": pr["url"], "data": {"prs": [pr]}}
    await client.put(f"/api/v1/runs/{run_id}/outputs/change_set", json=output)
    shown = {k: pr[k] for k in ("repo", "number", "url")}

    row = (await client.get("/api/v1/runs")).json()[0]

    assert row["task_title"] == "Do the thing"
    assert row["current_stage"] == {"id": "implement", "label": "Implement", "status": "running"}
    assert row["prs"] == [{**shown, "state": "open", "merge_review": None}]  # not merged: nothing to say yet

    merged = {**output, "state": "merged", "data": {"prs": [pr], "merge_review": "auto_merged"}}
    await client.put(f"/api/v1/runs/{run_id}/outputs/change_set", json=merged)
    row = (await client.get("/api/v1/runs")).json()[0]
    # what happened, not what classify predicted (`human_review` above)
    assert row["prs"] == [{**shown, "state": "merged", "merge_review": "auto_merged"}]


async def test_a_malformed_change_set_or_classification_does_not_break_the_list(client: AsyncClient) -> None:
    run_id = await _run(client, "a")
    steps = f"/api/v1/runs/{run_id}/steps"
    label = (
        await client.post(steps, json={"stage_id": "label_prs", "executor": "github", "started_at": T0.isoformat()})
    ).json()
    body = {"status": "finished", "outcome": "passed", "outputs": {"classification": None}}
    assert (await client.patch(f"/api/v1/steps/{label['id']}", json=body)).status_code == HTTPStatus.OK
    output = {"output_type": "change_set", "state": "open", "data": {"prs": [{"repo": "o/r"}]}}
    assert (await client.put(f"/api/v1/runs/{run_id}/outputs/change_set", json=output)).status_code == HTTPStatus.OK

    response = await client.get("/api/v1/runs")

    assert response.status_code == HTTPStatus.OK, response.text
    assert response.json()[0]["prs"] == []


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
