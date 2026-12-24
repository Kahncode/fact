"""
`start_next` over a project's pools: the highest priority that can take a run, equal ones in turn, chosen at each grant.

Acme declares two pools, `friend` and `mine`, each with a runner connected; Temporal is a fake recording each start and
each grant.
"""

from collections.abc import Iterator
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api.auth import pool_tokens
from fact.api.scheduler import start_next
from fact.api.sync.budget import Deadline
from fact.api.sync.run import sync_pass
from fact.core.models import Run, Step
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import FakeApp
from scheduler_env import FakeTemporal, connect_runner, declare_pools, write_config
from task_repo import PROJECT

FRIEND, MINE = f"{PROJECT}/friend", f"{PROJECT}/mine"
ENDED = {"status": "finished", "outcome": "succeeded", "ended_at": "2026-11-28T00:00:00Z"}


@pytest.fixture
def priorities() -> tuple[int, int]:
    return 10, 0  # friend's and mine's


@pytest.fixture
def cap() -> int:
    return 1  # each pool's max_concurrent_runs


@pytest.fixture
def settings(
    tmp_path: Path, checkout: Path, priorities: tuple[int, int], cap: int, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Settings]:
    friend, mine = (f"priority: {priority}, max_concurrent_runs: {cap}" for priority in priorities)
    project = checkout / ".fact" / "project.yaml"
    project.write_text(project.read_text(encoding="utf-8") + "workflows:\n  plan: plan\n", encoding="utf-8")
    declare_pools(checkout, f"{{name: mine, {mine}}}", f"{{name: friend, {friend}}}")
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, checkout)))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def temporal(app: FastAPI, acme_app: FakeApp) -> FakeTemporal:
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))  # type: ignore[arg-type]
    app.state.temporal = FakeTemporal()
    await connect_runner(app.state, FRIEND, machine="friend-1")
    await connect_runner(app.state, MINE, machine="mine-1")
    return app.state.temporal


async def _pause(client: AsyncClient, pool: str) -> None:
    response = await client.put(f"/api/v1/pools/{pool}/pause", json={"reason": "holiday", "until": "2099-01-01T00:00Z"})
    assert response.status_code == HTTPStatus.OK, response.text


async def _slot(client: AsyncClient, run_id: str, *, ask: bool) -> None:
    response = await client.post(f"/api/v1/runs/{run_id}/slot", json={"ask": ask})
    assert response.status_code == HTTPStatus.OK, response.text


async def _pool_of(app: FastAPI, run_id: str) -> str | None:
    async with app.state.sessions() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        return run.pool


@pytest.mark.usefixtures("temporal")
async def test_a_run_starts_on_the_highest_priority_pool_then_once_it_is_full_on_the_next(app: FastAPI) -> None:
    first, second, third = [await start_next(app.state, PROJECT) for _ in range(3)]

    assert [r.pool for r in (*first.started, *second.started)] == [FRIEND, MINE]
    assert (third.started, third.reason) == (
        [],
        f"runner pool {FRIEND} max_concurrent_runs 1 reached; runner pool {MINE} max_concurrent_runs 1 reached",
    )


async def test_a_paused_pool_is_skipped_by_the_scheduler_and_by_a_persons_start(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await _pause(client, FRIEND)

    (scheduled,) = (await start_next(app.state, PROJECT)).started
    mine = await client.post("/api/v1/runs", json={"task_key": "gh:acme/app#6"})  # past the cap of 1

    assert (scheduled.pool, mine.json()["pool"]) == (MINE, MINE)
    assert temporal.inputs[mine.json()["workflow_id"]][1].runner_pool == MINE  # type: ignore[attr-defined]


@pytest.mark.usefixtures("temporal")
async def test_a_planning_session_skips_a_paused_pool(app: FastAPI, client: AsyncClient) -> None:
    await _pause(client, FRIEND)

    started = await client.post(f"/api/v1/projects/{PROJECT}/planning-sessions", json={"message": "Plan the widget"})

    assert started.status_code == HTTPStatus.CREATED, started.text
    assert await _pool_of(app, started.json()["run"]["run_id"]) == MINE


@pytest.mark.parametrize(("priorities", "cap"), [((0, 0), 2)])
@pytest.mark.usefixtures("temporal")
async def test_equal_pools_with_free_slots_take_the_starts_in_turn(app: FastAPI) -> None:
    pools = [r.pool for _ in range(3) for r in (await start_next(app.state, PROJECT)).started]

    assert pools in ([FRIEND, MINE, FRIEND], [MINE, FRIEND, MINE])


async def test_a_run_whose_pool_is_paused_goes_on_in_the_next_pool_that_can_take_it(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    (run,) = (await start_next(app.state, PROJECT)).started
    await client.post("/api/v1/scheduler/off")  # no new task takes the slot
    await _pause(client, FRIEND)

    held = (await client.get(f"/api/v1/runs/{run.run_id}/pool-hold")).json()["hold"]
    assert held["pool"] == FRIEND  # its next runner step stops there, and gives its slot back
    await _slot(client, run.run_id, ask=False)
    await _slot(client, run.run_id, ask=True)

    assert temporal.granted == [(run.workflow_id, MINE)]
    assert await _pool_of(app, run.run_id) == MINE
    assert (await client.get(f"/api/v1/runs/{run.run_id}/pool-hold")).json()["hold"] is None  # it goes on there


async def test_a_runner_configuration_error_pauses_the_pool_the_run_is_on_and_it_goes_on_in_the_next(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    (full,) = (await start_next(app.state, PROJECT)).started  # `friend` is full
    (run,) = (await start_next(app.state, PROJECT)).started
    await client.post("/api/v1/scheduler/off")  # no new task takes the slot

    raised = await client.post(f"/api/v1/runs/{run.run_id}/runner-configuration-error", json={"reason": "no key"})

    assert (raised.status_code, raised.json()["pool"]) == (HTTPStatus.OK, MINE), raised.text
    problems = (await client.get(f"/api/v1/projects/{PROJECT}/problems")).json()
    assert [(p["case"], p["pool"]) for p in problems if p["case"].startswith("pool_")] == [("pool_misconfigured", MINE)]
    await _slot(client, run.run_id, ask=False)
    await _slot(client, run.run_id, ask=True)
    assert temporal.granted == []  # `mine` is paused and `friend` is full
    await client.patch(f"/api/v1/runs/{full.run_id}", json=ENDED)
    assert temporal.granted == [(run.workflow_id, FRIEND)]


async def test_a_run_on_a_lower_pool_stays_there_when_a_higher_one_frees_up(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    (high,) = (await start_next(app.state, PROJECT)).started
    (low,) = (await start_next(app.state, PROJECT)).started

    await client.patch(f"/api/v1/runs/{high.run_id}", json=ENDED)  # `friend` is free: the next task takes it

    assert temporal.granted == []
    assert await _pool_of(app, low.run_id) == MINE
    assert (await client.get(f"/api/v1/runs/{low.run_id}/pool-hold")).json()["hold"] is None
    runs = {r["workflow_id"]: r["id"] for r in (await client.get("/api/v1/runs")).json()}
    assert await _pool_of(app, runs[temporal.started[-1]]) == FRIEND


@pytest.mark.usefixtures("temporal")
async def test_a_token_of_one_pool_reaches_a_run_on_another_whose_step_records_its_pool_and_machine(
    app: FastAPI, client: AsyncClient
) -> None:
    (run,) = (await start_next(app.state, PROJECT)).started
    async with app.state.sessions() as session:
        token = (await pool_tokens.create(session, MINE, "pc")).token
    headers = {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": "mine-1"}
    body = {"stage_id": "implement", "executor": "agent", "attempt": 1, "queued_at": "2026-11-28T00:00:00Z"}

    step = await client.post(f"/api/v1/runs/{run.run_id}/steps", json={**body, "machine_id": "pc-9"}, headers=headers)
    control = await client.post(f"/api/v1/runs/{run.run_id}/steps", json={**body, "stage_id": "ci"}, headers=headers)

    assert (step.status_code, control.status_code) == (HTTPStatus.CREATED, HTTPStatus.CREATED), step.text
    async with app.state.sessions() as session:
        rows = [await session.get(Step, answer.json()["id"]) for answer in (step, control)]
    assert [(r.pool, r.machine_id) for r in rows if r] == [
        (FRIEND, "pc-9"),
        (None, None),
    ]  # the run's pool, not the token's


@pytest.mark.usefixtures("temporal")
async def test_the_preview_and_the_pool_list_show_each_priority_and_the_pool_each_run_would_get(
    client: AsyncClient,
) -> None:
    preview = (await client.get("/api/v1/scheduler/preview")).json()
    listed = (await client.get(f"/api/v1/pools/{PROJECT}")).json()

    assert {p["pool"]: p["priority"] for p in preview["pools"] if p["project"] == PROJECT} == {FRIEND: 10, MINE: 0}
    assert [(p["name"], p["priority"]) for p in listed] == [(FRIEND, 10), (MINE, 0)]
    assert [(t["task"]["task_id"], t["pool"]) for t in preview["tasks"]] == [
        ("4", FRIEND),
        ("5", MINE),
        ("6", None),  # both full by then
        ("7", None),  # it waits on #6
    ]
