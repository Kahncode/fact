"""
A pool without `max_concurrent_runs`: its runners' free slots alone limit what the scheduler starts and grants.

What a person starts or waits on goes past them, and uses one while there is one.
"""

from collections.abc import Iterator
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api.scheduler import start_all, start_next
from fact.api.sync.budget import Deadline
from fact.api.sync.run import sync_pass
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import FakeApp
from scheduler_env import POOL, SCHEDULE, FakeTemporal, connect_runner, set_due, write_config
from task_repo import PROJECT, write

NO_FREE_SLOT = f"the runners of pool {POOL} have no free slot"
SCHEDULED = ("a", "b", "c")  # due tasks beside acme's three ready issues: six to start


@pytest.fixture
def cap() -> int | None:
    return None  # the pool's max_concurrent_runs: none stated


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, cap: int | None, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    files = {f".fact/schedules/{name}.yaml": SCHEDULE.format(name=name) for name in SCHEDULED}
    write(checkout, files | {f".fact/prompts/{name}.md": "Do it.\n" for name in SCHEDULED})
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, checkout, pool_cap=cap)))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def temporal(app: FastAPI, acme_app: FakeApp) -> FakeTemporal:
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))  # type: ignore[arg-type]
    await set_due(app, *(f"fact:{PROJECT}/{name}" for name in SCHEDULED))
    app.state.temporal = FakeTemporal()
    return app.state.temporal


async def _slot(client: AsyncClient, run_id: str, *, ask: bool, past_cap: bool = False) -> dict:
    response = await client.post(f"/api/v1/runs/{run_id}/slot", json={"ask": ask, "past_cap": past_cap})
    assert response.status_code == HTTPStatus.OK, response.text
    return response.json()


@pytest.mark.parametrize(("cap", "started"), [(None, 5), (3, 3)])
async def test_five_free_slots_take_five_runs_or_as_many_as_the_pools_cap(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, cap: int | None, started: int
) -> None:
    await connect_runner(app.state, free=5)

    await start_all(app.state)

    assert len(temporal.started) == started  # of six
    preview = (await client.get("/api/v1/scheduler/preview")).json()
    assert [p["max_concurrent_runs"] for p in preview["pools"] if p["pool"] == POOL] == [cap]
    assert {t["hold"] for t in preview["tasks"]} >= {"runners" if cap is None else "cap"}


async def test_with_no_free_slot_only_a_persons_start_goes(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await connect_runner(app.state, free=0)
    task = {"task_key": "gh:acme/app#6", "project": PROJECT}

    scheduled = await client.post("/api/v1/runs", json=task | {"scheduled": True})
    assert (scheduled.status_code, scheduled.json()["detail"]) == (HTTPStatus.CONFLICT, NO_FREE_SLOT)

    by_hand = await client.post("/api/v1/runs", json=task)
    assert by_hand.status_code == HTTPStatus.CREATED, by_hand.text
    assert temporal.started == [by_hand.json()["workflow_id"]]


async def test_with_no_free_slot_a_run_gets_its_slot_back_only_when_a_person_waits_on_it(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await connect_runner(app.state, free=1)
    (run,) = (await start_next(app.state, PROJECT)).started  # it takes the one free slot
    await _slot(client, run.run_id, ask=False)  # a long wait

    asked = await _slot(client, run.run_id, ask=True)
    assert (asked["holds_slot"], asked["wants_slot"]) == (False, True)
    assert (await start_next(app.state, PROJECT)).reason == NO_FREE_SLOT
    assert temporal.signals == []

    resumed = await _slot(client, run.run_id, ask=True, past_cap=True)  # as a light workspace asks
    assert (resumed["holds_slot"], resumed["wants_slot"]) == (True, False)


async def test_a_persons_start_uses_a_free_slot_the_scheduler_then_no_longer_gives(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    """Without a cap to count it, the scheduler would start a run too many until the runner's next heartbeat."""
    await connect_runner(app.state, free=2)
    by_hand = await client.post("/api/v1/runs", json={"task_key": "gh:acme/app#6", "project": PROJECT})
    assert by_hand.status_code == HTTPStatus.CREATED, by_hand.text

    await start_all(app.state)

    assert len(temporal.started) == 2  # noqa: PLR2004 - the person's and one of the scheduler's


async def test_a_resumed_session_uses_a_free_slot_the_scheduler_then_no_longer_gives(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await connect_runner(app.state, free=1)
    (run,) = (await start_next(app.state, PROJECT)).started
    await _slot(client, run.run_id, ask=False)
    await connect_runner(app.state, free=1)  # its next heartbeat: the slot is free again

    await _slot(client, run.run_id, ask=True, past_cap=True)

    assert temporal.started == [run.workflow_id]  # the pass after the answer started nothing on it
