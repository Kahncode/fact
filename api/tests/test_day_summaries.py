"""When a day's Insights are computed and when they are read back (`fact.api.day_summaries`)."""

import asyncio
from collections.abc import Sequence
from datetime import timedelta
from decimal import Decimal
from http import HTTPStatus
from statistics import quantiles
from typing import Any

import pytest
from fact.api import day_summaries
from fact.api.day_compute import ComputedDay, compute_days
from fact.api.insight_periods import Period
from fact.core.day_summary_models import DaySummary, ProjectDay
from fact.core.models import Project, Run, RunOutputRow
from fastapi import FastAPI
from httpx import AsyncClient
from insights_env import DAY1, _run, _step, set_now, today  # noqa: F401 - the clock
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from statement_log import statements

PROJECT, WORKFLOW = "/api/v1/projects/fact/insights", "/api/v1/projects/fact/workflows/task/insights"
MANIFESTS = [[{"id": "implement", "label": "Implement", "executor": executor}] for executor in ("agent", "shell")]


async def _add(app: FastAPI, *rows: Run | RunOutputRow) -> None:
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project.id).where(Project.name == "fact"))
        for row in rows:
            if isinstance(row, Run):
                row.project_id = project
            session.add(row)
            await session.flush()
        await session.commit()


async def _change(app: FastAPI, run: str, **values: Any) -> None:  # noqa: ANN401
    async with app.state.sessions() as session:
        await session.execute(update(Run).where(Run.id == run).values(**values))
        await session.commit()


async def _get(client: AsyncClient, url: str = PROJECT, days: int = 7) -> dict[str, Any]:
    response = await client.get(url, params={"days": days})
    assert response.status_code == HTTPStatus.OK, response.text
    return response.json()


async def _cost(client: AsyncClient) -> Decimal:
    return Decimal((await _get(client))["cost_usd"])


@pytest.mark.parametrize("url", [PROJECT, WORKFLOW])
async def test_a_second_load_of_settled_days_reads_summaries_alone(app: FastAPI, client: AsyncClient, url: str) -> None:
    await _add(app, _run("r1", 1, "2", outcome="succeeded", manifest=MANIFESTS[0]))
    async with app.state.sessions() as session:
        session.add(_step("r1", "implement", 60, "2"))
        await session.commit()
    first = await _get(client, url)

    with statements(app) as found:
        second = await _get(client, url)

    assert second == first
    assert (second["runs"], second["models"][0]["steps"]) == (1, 1)
    assert [s for s in found if "steps" in s.lower().split()] == []
    assert [s for s in found if "runs.cost_usd" in s or "runs.status" in s] == []
    assert not [s for s in found if s.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))]
    # only a workflow's medians need the value of each run
    assert any("day_summaries.run_values" in s for s in found) is (url == WORKFLOW)


async def test_a_day_with_an_open_run_is_computed_again_the_next_day_and_a_settled_one_never(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _add(app, _run("settled", 1, "1"), _run("open", 2, "10", status="running"), _run("unmerged", 3, "100"))
    change_set = RunOutputRow(run_id="unmerged", key="change_set", output_type="change_set", state="open", data={})
    await _add(app, change_set)
    assert await _cost(client) == Decimal(111)

    for run, cost in (("settled", 2), ("open", 20), ("unmerged", 200)):
        await _change(app, run, cost_usd=cost)
    set_now(monkeypatch, DAY1.replace(hour=23, minute=59) + timedelta(days=3))
    assert await _cost(client) == Decimal(111)  # the same UTC day

    set_now(monkeypatch, DAY1.replace(hour=0) + timedelta(days=4))
    assert await _cost(client) == Decimal(221)


async def test_a_day_without_runs_is_not_computed_again(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    computed: list[Period] = []

    async def compute(session: AsyncSession, project_id: int, period: Period) -> Sequence[ComputedDay]:
        computed.append(period)
        return await compute_days(session, project_id, period)

    monkeypatch.setattr(day_summaries, "compute_days", compute)
    first = await _get(client)
    await _get(client)
    set_now(monkeypatch, DAY1 + timedelta(days=4))
    await _get(client)

    new = (DAY1 + timedelta(days=3)).date()
    assert [(p.first.isoformat(), p.last.isoformat()) for p in computed] == [
        (first["first_day"], first["last_day"]),
        (new.isoformat(), new.isoformat()),
    ]


async def test_a_run_merged_days_later_counts_its_cost_and_its_merge_on_the_day_it_was_created(
    app: FastAPI, client: AsyncClient
) -> None:
    merged = RunOutputRow(run_id="r1", key="change_set", output_type="change_set", state="merged", data={})
    merged.updated_at = DAY1 + timedelta(days=2)
    await _add(app, _run("r1", 1, "3", outcome="succeeded", ended_at=merged.updated_at), merged)
    async with app.state.sessions() as session:
        session.add(_step("r1", "implement", 60, "3", hour=48))
        await session.commit()

    body = await _get(client)

    merges = [(d["day"], d["no_person"]) for d in body["merged_days"] if d["no_person"]]
    costs = [(d["day"], Decimal(d["cost_usd"]), d["runs"]) for d in body["cost_days"] if d["runs"]]
    assert (merges, costs) == ([("2026-01-01", 1)], [("2026-01-01", Decimal(3), 1)])


async def test_two_requests_for_one_uncomputed_day_both_answer_and_store_one_summary(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _add(app, _run("r1", 1, "3"))
    both = asyncio.Barrier(2)

    async def compute(session: AsyncSession, project_id: int, period: Period) -> Sequence[ComputedDay]:
        days = await compute_days(session, project_id, period)
        async with asyncio.timeout(10):
            await both.wait()  # neither stored the day yet
        return days

    monkeypatch.setattr(day_summaries, "compute_days", compute)
    first, second = await asyncio.gather(_get(client), _get(client))

    assert first == second
    assert first["runs"] == 1
    async with app.state.sessions() as session:
        counts = [await session.scalar(select(func.count()).select_from(table)) for table in (DaySummary, ProjectDay)]
    assert counts == [1, 7]


async def test_a_summary_of_older_definitions_is_computed_again_when_read(app: FastAPI, client: AsyncClient) -> None:
    await _add(app, _run("r1", 1, "1"))
    await _get(client)
    await _change(app, "r1", cost_usd=2)
    async with app.state.sessions() as session:
        await session.execute(update(ProjectDay).values(definitions=day_summaries.DEFINITIONS - 1))
        await session.commit()

    assert await _cost(client) == Decimal(2)


async def test_medians_and_percentiles_are_those_of_the_runs_across_days_and_versions(
    app: FastAPI, client: AsyncClient
) -> None:
    machine = {1: [10.0, 700.0, 30.5], 2: [5.0], 3: [90.0, 20.0, 41.25, 1000.0]}
    runs = [
        _run(
            f"r{day}-{n}",
            day,
            str(seconds),
            outcome="succeeded",
            machine_seconds=seconds,
            manifest=MANIFESTS[n % 2],
            started_at=DAY1,
            ended_at=DAY1 + timedelta(seconds=seconds * 3),
        )
        for day, values in machine.items()
        for n, seconds in enumerate(values)
    ]
    await _add(app, *runs)

    body = await _get(client, WORKFLOW)

    every = [seconds for values in machine.values() for seconds in values]
    middle = quantiles(every, n=4, method="inclusive")[1]
    headline = body["headline"]
    found = (headline["median_machine_seconds"], headline["median_total_seconds"])
    assert found == pytest.approx((middle, middle * 3))
    days = [day for day in body["time_days"] if day["runs"] > 1]
    for day, values in zip(days, (machine[1], machine[3]), strict=True):
        low, middle, high = quantiles(values, n=4, method="inclusive")
        for spread in (day["machine_seconds"], day["cost_usd"]):
            assert (spread["p25"], spread["median"], spread["p75"]) == pytest.approx((low, middle, high))


async def test_a_project_added_today_has_no_full_day_yet(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with app.state.sessions() as session:
        await session.execute(update(Project).values(created_at=DAY1))
        await session.commit()
    found = []
    for days in (0, 1):
        set_now(monkeypatch, DAY1 + timedelta(days=days))
        found.append([(await _get(client, url))["no_full_day_yet"] for url in (PROJECT, WORKFLOW)])

    assert found == [[True, True], [False, False]]
