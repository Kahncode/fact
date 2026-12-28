"""Stop comparison (`fact.api.comparison_stop`): what it stops, what it keeps and what it leaves alone."""

# ruff: noqa: F811 - the tests take the fixtures imported from benchmark_env by name

from http import HTTPStatus

import pytest
from benchmark_env import (
    URL,
    end_run,
    fill_through,
    settings,  # noqa: F401 - fixture
    temporal,  # noqa: F401 - fixture
)
from comparison_env import COMPARISONS, RARE, arms, counts, going_runs, read_comparison, ready, start_comparison
from fact.api import benchmark_starts
from fact.api.dry_start import BenchmarkStart, DryStart
from fact.api.start_task import RunStart, RunStarted, start_task
from fastapi import FastAPI
from httpx import AsyncClient
from scheduler_env import FakeTemporal
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State


async def test_stopping_a_comparison_stops_what_only_it_needs_and_keeps_what_ended(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    alone, shared = await ready(app, client, 2)
    stopped, other = await start_comparison(client, alone, shared), await start_comparison(client, shared)
    first, needed = going_runs(temporal)
    assert [first.task.key, needed.task.key] == [alone, shared]
    await end_run(client, first, "cfg-1", reached=RARE)
    [going] = going_runs(temporal, first, needed)  # the default's turn on the same task

    asked = [await client.post(f"{COMPARISONS}/{stopped}/stop") for _ in range(2)]

    assert [each.status_code for each in asked] == [HTTPStatus.OK] * 2
    assert {id_ for id_, (_, run) in temporal.inputs.items() if run == going} == set(temporal.cancelled)
    await end_run(client, going, "cfg-1", outcome="stopped")
    assert going_runs(temporal, first, needed, going) == []  # nothing more starts on its task
    read = await read_comparison(client, stopped)
    assert (read["state"], counts(read)) == ("stopped", {"on": (1, 1), "default": (0, 0)})
    await fill_through(client, temporal, "cfg-1", (first, going), reached=RARE)
    assert (await read_comparison(client, other))["state"] == "finished"


async def test_stopping_a_comparison_leaves_a_run_the_timeline_counts_on(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    [key] = await ready(app, client)
    comparison_id = await start_comparison(client, key)
    [first] = going_runs(temporal)
    await end_run(client, first, "cfg-1", reached=RARE)
    assert arms(going_runs(temporal, first)) == ["default"]
    assert (await client.post(f"{URL}/run", json={"task_key": key})).status_code == HTTPStatus.OK

    await client.post(f"{COMPARISONS}/{comparison_id}/stop")

    assert temporal.cancelled == []


async def test_a_run_being_started_as_its_comparison_is_stopped_is_cancelled(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, monkeypatch: pytest.MonkeyPatch
) -> None:
    [key] = await ready(app, client)
    comparison_id = await start_comparison(client, key)
    [first] = going_runs(temporal)

    async def stopped_meanwhile(  # noqa: PLR0913 - what `start_task` takes
        state: State, body: RunStart, session: AsyncSession, *, dry: DryStart, benchmark: BenchmarkStart, kept_pool: str
    ) -> RunStarted:
        assert (await client.post(f"{COMPARISONS}/{comparison_id}/stop")).status_code == HTTPStatus.OK
        assert temporal.cancelled == []  # the run has no row yet
        return await start_task(state, body, session, dry=dry, benchmark=benchmark, kept_pool=kept_pool)

    monkeypatch.setattr(benchmark_starts, "start_task", stopped_meanwhile)
    await end_run(client, first, "cfg-1", reached=RARE)

    [late] = going_runs(temporal, first)
    assert temporal.cancelled == [id_ for id_, (_, run) in temporal.inputs.items() if run == late]
    assert (await read_comparison(client, comparison_id))["state"] == "stopped"


@pytest.mark.parametrize("filling", [False, True])
async def test_stopping_a_comparison_stops_the_run_of_a_task_deleted_meanwhile(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, *, filling: bool
) -> None:
    deleted, kept = await ready(app, client, 2)
    comparison_id = await start_comparison(client, deleted, kept)
    first, other = going_runs(temporal)
    await end_run(client, first, "cfg-1", reached=RARE)
    [going] = going_runs(temporal, first, other)
    assert (going.task.key, arms([going])) == (deleted, ["default"])
    if filling:  # the open fill holds its point, and runs a deleted task no more
        assert (await client.post(f"{URL}/run", json={"task_key": deleted})).status_code == HTTPStatus.OK
    assert (await client.delete(f"{URL}/tasks/{deleted}")).status_code == HTTPStatus.OK
    await end_run(client, other, "cfg-1", reached=RARE)  # leaves the deleted task out
    read = await read_comparison(client, comparison_id)
    assert [bool(task["left_out"]) for task in read["task_results"]] == [True, False]

    await client.post(f"{COMPARISONS}/{comparison_id}/stop")

    in_progress = going_runs(temporal, first, other)
    assert going in in_progress
    assert set(temporal.cancelled) == {id_ for id_, (_, run) in temporal.inputs.items() if run in in_progress}
