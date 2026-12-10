"""Insights per project and per workflow: each number over a small known set of runs and steps."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from http import HTTPStatus
from typing import Any

import pytest
from fact.core.models import Project, Run, RunOutputRow, Step
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

DAY1 = datetime(2026, 1, 1, 9, tzinfo=UTC)
WINDOW = {"from": "2026-01-01T00:00:00Z", "to": "2026-01-04T00:00:00Z"}
IMPLEMENT = {"id": "implement", "label": "Implement", "executor": "agent"}
MANIFEST_NEW = [IMPLEMENT, {"id": "checks", "label": "Checks", "executor": "shell"}]
MANIFEST_OLD = [IMPLEMENT, {"id": "open_pr", "label": "Open PR", "executor": "github"}]


def _step(run: str, stage: str, seconds: float, cost: str | None = None, **fields: Any) -> Step:  # noqa: ANN401
    start = DAY1 + timedelta(hours=fields.pop("hour", 0))
    values = {"executor": "agent", "status": "finished", "outcome": "passed", "harness": "claude" if cost else None}
    values |= {"started_at": start, "ended_at": start + timedelta(seconds=seconds)} | fields
    return Step(run_id=run, stage_id=stage, cost_usd=Decimal(cost) if cost else None, **values)


def _classified(run: str, route: str) -> Step:
    """Return a classify step with its route: the workflow's own prediction, which Insights never reads."""
    return _step(run, "open_pr", 0, executor="github", outputs={"classification": {"route": route}})


def _merged(run: str, review: str, day: int = 1, prs: int = 1) -> RunOutputRow:
    data = {"prs": [{"repo": "example/fact", "number": n} for n in range(prs)], "merge_review": review}
    merged_at = DAY1 + timedelta(days=day - 1, hours=5)
    return RunOutputRow(
        run_id=run, key="change_set", output_type="change_set", state="merged", data=data, updated_at=merged_at
    )


def _run(name: str, day: int, cost: str = "0", **fields: Any) -> Run:  # noqa: ANN401
    values = {"workflow_type": "task", "status": "finished", "task_key": f"task:{name}"} | fields
    created = DAY1 + timedelta(days=day - 1)
    return Run(id=name, workflow_id=name, created_at=created, cost_usd=Decimal(cost), **values)


R1_TOKENS = {"tokens_in": 1000, "tokens_out": 100, "cache_read_tokens": 600, "cache_write_tokens": 300}


@pytest.fixture
async def seeded(app: FastAPI) -> None:
    """
    Six runs in the window and one before it.

    r1 auto merged (implement retried) with two PRs on day 1: classify routed it to review, and `merge_all` merged it
    with no one's review; r2 merged after a maintainer's approval on day 3 (classify had routed it `auto_merge`),
    touched; r3 failed at checks after a touch, r4 stopped
    (`plan` workflow), r5 still running with a finished agent step that reported no cost, r6 (`plan` workflow)
    succeeded after a question answered on the task, with no touch.
    """
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project.id).where(Project.name == "fact"))
        runs = [
            _run("r0", 0, "9", outcome="succeeded", worker_version="b0"),
            _run("r1", 1, "1.5", outcome="succeeded", worker_version="b1", manifest=MANIFEST_OLD, fact_version="0.5.1"),
            _run(
                "r2",
                1,
                "2",
                outcome="succeeded",
                worker_version="b1",
                fact_version="0.5.2",
                home_sha="h2",
                human_touches=1,
            ),
            _run("r3", 2, "1", outcome="failed", worker_version="b2", human_touches=1),
            _run("r4", 2, outcome="stopped", workflow_type="plan", human_touches=1),
            _run("r5", 3, status="running", worker_version="b2", manifest=MANIFEST_NEW, cost_unknown_steps=1),
            _run("r6", 3, outcome="succeeded", workflow_type="plan"),
        ]
        for run in runs:
            run.project_id = project
        session.add_all(runs)
        await session.flush()
        session.add_all(
            [
                _step("r0", "implement", 999, "9"),
                _step("r1", "implement", 100, "1", model="sonnet", **R1_TOKENS),
                _step("r1", "implement", 60, "0.5", attempt=2, hour=1),
                _classified("r1", "human_review"),
                _merged("r1", "auto_merged", prs=2),
                _step("r2", "implement", 200, "2"),
                _classified("r2", "auto_merge"),
                _merged("r2", "human_review", day=3),
                _step("r3", "implement", 50, "1"),
                _step("r3", "checks", 30, executor="shell", outcome="failed_checks", hour=1),
                _step("r5", "plan", 10, harness="claude", tokens_in=50, tokens_out=5),
                _step(
                    "r5",
                    "implement",
                    0,
                    status="running",
                    outcome=None,
                    ended_at=None,
                    harness="claude",
                    hour=1,
                    tokens_in=999,  # not finished: not counted
                ),
                _step("r6", "needs_human", 600, executor="gate", wait_seconds=600),
            ]
        )
        await session.commit()


def _stage(found: dict[str, Any]) -> tuple[Any, ...]:
    keys = ("stage_id", "label", "runs", "attempts", "retries", "cost_unknown_steps", "failed_runs")
    numbers = (Decimal(found["cost_usd"]), Decimal(found["cost_per_run_usd"]), found["machine_seconds"])
    return (*(found[k] for k in keys), *numbers, found["machine_seconds_per_run"])


EXPECTED_STAGES = [
    ("implement", "Implement", 4, 5, 1, 0, 0, Decimal("4.5"), Decimal("1.125"), 410.0, 102.5),
    ("checks", "Checks", 1, 1, 0, 0, 1, Decimal(0), Decimal(0), 30.0, 30.0),
    ("open_pr", "Open PR", 2, 2, 0, 0, 0, Decimal(0), Decimal(0), 0.0, 0.0),
    ("plan", "plan", 1, 1, 0, 1, 0, Decimal(0), Decimal(0), 10.0, 10.0),
]
# r6's gate: all of its time was a wait, so no machine time
GATE_STAGE = ("needs_human", "needs_human", 1, 1, 0, 0, 0, Decimal(0), Decimal(0), 0.0, 0.0)


@pytest.mark.usefixtures("seeded")
async def test_project_insights_count_each_number(client: AsyncClient) -> None:
    response = await client.get("/api/v1/projects/fact/insights", params=WINDOW)
    assert response.status_code == HTTPStatus.OK, response.text
    body = response.json()
    days = [(d["day"], d["auto_merged"], d["human_review"], d["failed"], d["other"]) for d in body["days"]]
    assert days == [("2026-01-01", 1, 1, 0, 0), ("2026-01-02", 0, 0, 1, 1), ("2026-01-03", 0, 0, 0, 2)]
    assert (body["from"], body["runs"], body["tasks_done"], body["cost_unknown_steps"]) == (
        "2026-01-01T00:00:00Z",
        6,
        3,
        1,
    )
    assert (Decimal(body["cost_usd"]), Decimal(body["cost_per_task_usd"])) == (Decimal("4.5"), Decimal("1.5"))
    # finished r1..r4 and r6: r2 was reviewed, r3 touched, r4 stopped, r6 had a gate answered on the task;
    # of the two merged, fact merged r1
    assert (body["needed_person_share"], body["auto_merged_share"]) == (0.8, 0.5)
    assert [_stage(s) for s in body["stages"]] == [*EXPECTED_STAGES[:3], GATE_STAGE, EXPECTED_STAGES[3]]
    # r1 merged two PRs, one change set
    assert _merges(body) == [("2026-01-01", 1, 0), ("2026-01-02", 0, 0), ("2026-01-03", 0, 1)]


async def _runs_total(client: AsyncClient, **params: Any) -> int:  # noqa: ANN401
    window = {"since": WINDOW["from"], "until": WINDOW["to"]}
    response = await client.get("/api/v1/projects/fact/runs", params=window | params)
    assert response.status_code == HTTPStatus.OK, response.text
    return int(response.headers["X-Total-Count"])


@pytest.mark.usefixtures("seeded")
async def test_each_count_is_the_total_of_runs_filtered_as_its_link_does(client: AsyncClient) -> None:
    body = (await client.get("/api/v1/projects/fact/insights", params=WINDOW)).json()
    workflow = (await client.get("/api/v1/projects/fact/workflows/task/insights", params=WINDOW)).json()
    day2 = {"since": "2026-01-02T00:00:00Z", "until": "2026-01-03T00:00:00Z"}
    finished = await _runs_total(client, status="finished")
    stages = {s["stage_id"]: s for s in body["stages"]}
    implement = stages["implement"]["attempt_runs"]
    version2 = next(v for v in workflow["versions"] if v["number"] == 2)  # noqa: PLR2004 - the version
    counts = {
        "day's failed": (body["days"][1]["failed"], {"bucket": "failed", **day2}),
        "day's other": (body["days"][1]["other"], {"bucket": "other", **day2}),
        "auto merged": (sum(d["auto_merged"] for d in body["days"]), {"bucket": "auto_merged"}),
        "human review": (sum(d["human_review"] for d in body["days"]), {"bucket": "human_review"}),
        # the tile's Auto merged links to the merge filter: the `merge_all` run classify routed to review is there
        "auto merged tile": (round(body["auto_merged_share"] * 2), {"merge": "auto_merged"}),
        "needed a person": (round(body["needed_person_share"] * finished), {"needed_person": True}),
        "failed at checks": (stages["checks"]["failed_runs"], {"failed_stage": "checks"}),
        "implement once": (implement["once"], {"stage": "implement", "attempts": 1}),
        "implement twice": (implement["twice"], {"stage": "implement", "attempts": 2}),
        "implement more than once": (
            stages["implement"]["runs"] - implement["once"],
            {"stage": "implement", "min_attempts": 2},
        ),
        "version 2": (version2["runs"], {"workflow_type": "task", "version": 2}),
    }

    totals = {name: await _runs_total(client, **params) for name, (_, params) in counts.items()}

    assert totals == {name: count for name, (count, _) in counts.items()}
    assert list(totals.values()) == [1, 1, 1, 1, 1, 4, 1, 3, 1, 1, 1]  # none of them vacuous
    assert await _ids(client, merge="auto_merged") == ["r1"]


async def _ids(client: AsyncClient, **params: Any) -> list[str]:  # noqa: ANN401
    window = {"since": WINDOW["from"], "until": WINDOW["to"]}
    response = await client.get("/api/v1/projects/fact/runs", params=window | params)
    return [row["id"] for row in response.json()]


def _tokens(found: dict[str, Any]) -> tuple[int, ...]:
    return tuple(found["tokens"][k] for k in ("uncached_input", "cache_read", "cache_write", "output"))


@pytest.mark.usefixtures("seeded")
async def test_tokens_and_cost_per_harness_and_model(client: AsyncClient) -> None:
    body = (await client.get("/api/v1/projects/fact/insights", params=WINDOW)).json()
    # r1's first implement (sonnet) and r5's plan, which reported no cost; r5's running step is not counted
    assert _tokens(body) == (100 + 50, 600, 300, 100 + 5)
    models = [
        (m["harness"], m["model"], m["steps"], _tokens(m), Decimal(m["cost_usd"]), m["cost_unknown_steps"])
        for m in body["models"]
    ]
    assert models == [
        ("claude", None, 4, (50, 0, 0, 5), Decimal("3.5"), 1),
        ("claude", "sonnet", 1, (100, 600, 300, 100), Decimal(1), 0),
    ]
    workflow = (await client.get("/api/v1/projects/fact/workflows/task/insights", params=WINDOW)).json()
    assert _tokens(workflow) == _tokens(body)  # every step with tokens is a `task` run's
    assert [(s["stage_id"], _tokens(s)) for s in workflow["stages"]][::3] == [
        ("implement", (100, 600, 300, 100)),
        ("plan", (50, 0, 0, 5)),
    ]


def _merges(body: dict[str, Any]) -> list[tuple[str, int, int]]:
    return [(d["day"], d["no_person"], d["needed_person"]) for d in body["merged_days"]]


@pytest.mark.usefixtures("seeded")
async def test_workflow_insights_count_its_runs_and_give_the_latest_manifest(client: AsyncClient) -> None:
    response = await client.get("/api/v1/projects/fact/workflows/task/insights", params=WINDOW)
    assert response.status_code == HTTPStatus.OK, response.text
    body = response.json()
    assert body["runs"] == len(["r1", "r2", "r3", "r5"])  # r4 and r6 are `plan` runs
    assert [_stage(s) for s in body["stages"]] == EXPECTED_STAGES
    assert body["manifest"] == [{**s, "loops_to": None} for s in MANIFEST_NEW]
    assert [d["other"] for d in body["days"]] == [0, 0, 1]  # r5, still running
    # r1 merged two PRs, one change set
    assert _merges(body) == [("2026-01-01", 1, 0), ("2026-01-02", 0, 0), ("2026-01-03", 0, 1)]


@pytest.mark.usefixtures("seeded")
async def test_insights_across_projects_count_every_projects_runs(app: FastAPI, client: AsyncClient) -> None:
    async with app.state.sessions() as session:
        other = Project(name="other", home_repo="example/other")
        session.add(other)
        await session.flush()
        session.add(_run("o1", 2, "0.5", outcome="failed", project_id=other.id))
        await session.commit()

    everyone = (await client.get("/api/v1/insights", params=WINDOW)).json()
    fact = (await client.get("/api/v1/projects/fact/insights", params=WINDOW)).json()

    assert (everyone["runs"], fact["runs"]) == (7, 6)
    assert Decimal(everyone["cost_usd"]) == Decimal(5)
    assert [d["failed"] for d in everyone["days"]] == [0, 2, 0]
    assert "project" not in everyone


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
