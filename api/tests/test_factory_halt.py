"""
The kill switch's halt: while halted, `start_next` starts no task and grants no slot, and every start is refused (409).

acme's checkout declares `nightly`, which a test marks due as a fire would; Temporal is a fake that records each start
and signal. The client sends `fact dev`'s token, the service, which the admin routes take as a factory admin's.
"""

from collections.abc import Iterator
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api.mirror import store
from fact.api.scheduler import start_next
from fact.api.sync.budget import Deadline
from fact.api.sync.run import sync_pass
from fact.core.scheduler import Hold
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import FakeApp
from runner_github_env import runner_headers
from scheduler_env import POOL, FakeTemporal, connect_runner, write_config
from task_repo import PROJECT, write

NIGHTLY = f"fact:{PROJECT}/nightly"
SCHEDULE = "title: Nightly\ncron: '0 3 * * *'\nworkflow: maintenance\nprompt: nightly\npriority: urgent\n"
FIRED = datetime(2026, 11, 30, 3, 0, tzinfo=UTC)
REASON = {"reason": "a bad release"}


@pytest.fixture
def cap() -> int:
    return 1  # the pool's max_concurrent_runs


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, cap: int, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    write(checkout, {".fact/schedules/nightly.yaml": SCHEDULE, ".fact/prompts/nightly.md": "Tidy.\n"})
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, checkout, pool_cap=cap)))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def temporal(app: FastAPI, acme_app: FakeApp) -> FakeTemporal:
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))  # type: ignore[arg-type]
    app.state.temporal = FakeTemporal()
    await connect_runner(app.state)
    return app.state.temporal


async def _halt(client: AsyncClient) -> dict:
    response = await client.put("/api/v1/admin/halt", json=REASON)
    assert response.status_code == HTTPStatus.OK, response.text
    return response.json()


async def _release(client: AsyncClient) -> None:
    response = await client.request("DELETE", "/api/v1/admin/halt", json={"reason": "fixed"})
    assert response.status_code == HTTPStatus.NO_CONTENT, response.text


async def _slot(client: AsyncClient, run_id: str, *, ask: bool) -> None:
    response = await client.post(f"/api/v1/runs/{run_id}/slot", json={"ask": ask})
    assert response.status_code == HTTPStatus.OK, response.text


async def test_the_halt_is_stored_with_who_and_why_and_a_second_halt_keeps_it(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/admin/halt")).json() is None

    halted = await _halt(client)

    assert (halted["set_by"], halted["reason"]) == ("service token", "a bad release")
    again = await client.put("/api/v1/admin/halt", json={"reason": "another"})
    assert again.json() == halted  # its time, author and reason kept
    assert (await client.get("/api/v1/admin/halt")).json() == halted
    assert (await client.get("/api/v1/auth/session")).json()["halt"] == halted  # every page's banner reads it
    await _release(client)
    assert (await client.get("/api/v1/admin/halt")).json() is None


@pytest.mark.parametrize("cap", [3])  # #5 and #6 take two slots: one stays free
async def test_halted_start_next_starts_no_task_and_grants_no_slot_until_released(
    client: AsyncClient, app: FastAPI, temporal: FakeTemporal
) -> None:
    waiting = (await start_next(app.state, PROJECT)).started[0]
    await _slot(client, waiting.run_id, ask=False)  # it waits for review: its slot goes to the next task
    started = list(temporal.started)
    await _halt(client)

    await _slot(client, waiting.run_id, ask=True)  # changes requested: it asks for a slot again
    result = await start_next(app.state, PROJECT)

    assert (result.hold, result.started, result.granted) == (Hold.HALTED, [], [])
    assert "the factory is halted since" in result.reason
    assert (temporal.started, temporal.signals) == (started, [])
    await _release(client)  # fills every pool: the waiting run gets the slot first
    assert temporal.signals == [(waiting.workflow_id, "slot_granted")]


@pytest.mark.usefixtures("temporal")
async def test_halted_every_start_is_refused_naming_the_halt(client: AsyncClient) -> None:
    await _halt(client)
    issue = "gh:acme/app#4"

    refused = [
        await client.post("/api/v1/runs", json={"task_key": issue}),
        await client.post(f"/api/v1/projects/{PROJECT}/tasks/{issue.replace('#', '%23')}/plan", json={}),
        await client.post(f"/api/v1/projects/{PROJECT}/planning-sessions", json={"message": "Plan a thing"}),
        await client.post(f"/api/v1/projects/{PROJECT}/edit", json={"message": "Add a pool"}),
    ]

    for response in refused:
        assert response.status_code == HTTPStatus.CONFLICT, response.text
        assert "the factory is halted since" in response.json()["detail"]
        assert "a bad release" in response.json()["detail"]
    chats = (await client.get(f"/api/v1/projects/{PROJECT}/chats")).json()
    assert chats == []  # the refused new session left no session task


async def test_a_fire_while_halted_is_recorded_and_starts_after_release(
    client: AsyncClient, app: FastAPI, temporal: FakeTemporal
) -> None:
    await _halt(client)

    fired = await client.post(f"/api/v1/tasks/{NIGHTLY}/fire", headers=await runner_headers(app, POOL))

    assert fired.status_code == HTTPStatus.OK, fired.text
    async with app.state.sessions() as session:
        row = await store.find(session, NIGHTLY)
        assert row is not None
        assert row.due_since is not None  # recorded
    assert temporal.started == []
    await _release(client)
    assert temporal.started[0].startswith("run-fact-acme-nightly-")  # urgent: first once released
