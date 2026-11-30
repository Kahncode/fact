"""
`start_next` on file tasks: one start per call within the cap, on a run's end, serialized per pool, slots, the switch.

A run gives its slot back for a long wait and, asking for one again, is served before any new task.

The mirror holds acme's tasks (and `beta`'s, when it is registered) as the task sync read them; Temporal is a fake that
records each start.
"""

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api import scheduler
from fact.api.pool_lock import PoolLease
from fact.api.routers.run_start import RunStart, RunStarted
from fact.api.scheduler import BUSY, LEASE_LOST, OFF, start_all, start_next
from fact.api.sync.budget import Deadline
from fact.api.sync.run import sync_pass
from fact.api.usage_gate import UsageGate
from fact.core.models import PoolLock, Run
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from scheduler_env import BETA, FakeTemporal, FakeUsage, beta_tasks, five_hour, write_config
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State
from task_repo import PROJECT, copy_checkout

WAIT_S = 5.0
IN_ORDER = ["run-task-M2-01-1", "run-task-M2-02-1", "run-task-M1-02-1"]  # depth, then id


POOL = "local"  # every project's runner pool


@pytest.fixture
def cap() -> int:
    return 1  # the pool's max_concurrent_runs


@pytest.fixture
def with_beta() -> bool:
    return False  # project `beta`, on the same pool, is registered too


@pytest.fixture
def config(tmp_path: Path, checkout: Path, checkout_template: Path, cap: int, with_beta: bool) -> Path:  # noqa: FBT001
    beta = beta_tasks(copy_checkout(checkout_template, tmp_path / BETA)) if with_beta else None
    return write_config(tmp_path, checkout, pool_cap=cap, beta=beta)


@pytest.fixture
def settings(config: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(config))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def temporal(app: FastAPI) -> FakeTemporal:
    await sync_pass(app.state.settings, app.state.sessions, None, Deadline(60))  # the mirror reads origin/main
    app.state.temporal = FakeTemporal()
    app.state.scheduler.gate = UsageGate(app.state.settings.claude, fetch=FakeUsage(), environ={})
    return app.state.temporal


async def test_a_run_ending_starts_the_next_candidate_at_once(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    first = await start_next(app.state, POOL)
    assert [r.workflow_id for r in first.started] == ["run-task-M2-01-1"]
    assert (await start_next(app.state, POOL)).reason == "max_concurrent_runs 1 reached"

    ended = {"status": "finished", "outcome": "succeeded", "ended_at": "2026-11-28T00:00:00Z"}
    response = await client.patch(f"/api/v1/runs/{first.started[0].run_id}", json=ended)

    assert response.status_code == HTTPStatus.OK, response.text
    assert temporal.started == IN_ORDER[:2]  # the freed slot went to the next candidate, with no tick


@pytest.mark.parametrize(("cap", "with_beta"), [(3, True)])
async def test_projects_on_one_pool_share_its_cap_and_take_turns(app: FastAPI, temporal: FakeTemporal) -> None:
    await start_all(app.state)
    # tied at no active run, acme (by name) starts first; then beta has fewer active runs; then acme; the cap holds
    assert temporal.started == ["run-task-M2-01-1", "run-task-M5-01-1", "run-task-M2-02-1"]
    assert (await start_next(app.state, POOL)).reason == "max_concurrent_runs 3 reached"


@pytest.mark.parametrize("cap", [3])
async def test_start_all_fills_the_pool_in_start_order(app: FastAPI, temporal: FakeTemporal) -> None:
    await start_all(app.state)
    assert temporal.started == IN_ORDER


@pytest.mark.parametrize("cap", [3])
async def test_a_start_the_api_refuses_is_skipped_for_the_next(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = scheduler.candidates

    async def stale(*args: object) -> list:
        found = await real(*args)  # type: ignore[arg-type]
        body = {"workflow_id": "by-hand", "project": PROJECT, "task_key": "task:M2-01", "workflow_type": "standard"}
        await client.post("/api/v1/runs", json=body)  # Run now lands after the mirror's read
        return found

    monkeypatch.setattr(scheduler, "candidates", stale)
    result = await start_next(app.state, POOL)
    assert [s.task_key for s in result.skipped] == ["task:M2-01"]  # 409: it has a run now
    assert temporal.started == ["run-task-M2-02-1"]


async def test_two_concurrent_calls_for_one_pool_never_start_past_its_cap(
    app: FastAPI, temporal: FakeTemporal, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered, go = asyncio.Event(), asyncio.Event()
    real = scheduler.start_task

    async def held(state: State, body: RunStart, session: AsyncSession) -> RunStarted:
        entered.set()  # the first call passed the cap check and holds the pool
        await go.wait()
        return await real(state, body, session)

    monkeypatch.setattr(scheduler, "start_task", held)
    first = asyncio.create_task(start_next(app.state, POOL))
    await asyncio.wait_for(entered.wait(), WAIT_S)
    second = await asyncio.wait_for(start_next(app.state, POOL), WAIT_S)
    go.set()
    await asyncio.wait_for(first, WAIT_S)

    assert second.reason == BUSY  # the holder ran once more for it, and found the pool full
    assert temporal.started == ["run-task-M2-01-1"]


async def test_a_full_usage_window_starts_nothing(app: FastAPI, temporal: FakeTemporal) -> None:
    usage = FakeUsage(five_hour(0.95, datetime.now(UTC) + timedelta(hours=1)))
    app.state.scheduler.gate = UsageGate(app.state.settings.claude, fetch=usage, environ={})
    result = await start_next(app.state, POOL)
    await start_next(app.state, POOL)
    assert "five_hour 95% (reserve 10%)" in result.reason
    assert temporal.started == []
    assert usage.calls == 1  # resets_at is ahead: the gate's answer holds without a call


@pytest.mark.parametrize("cap", [3])
async def test_a_paused_project_starts_nothing_until_resumed(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    assert (await client.post(f"/api/v1/projects/{PROJECT}/pause")).json()["paused"] is True
    assert (await start_next(app.state, POOL)).started == []  # the pool's other projects have nothing ready
    assert (await client.post("/api/v1/scheduler/run-next")).status_code == HTTPStatus.OK  # nor by run-next
    assert temporal.started == []

    response = await client.post(f"/api/v1/projects/{PROJECT}/resume")

    assert response.json()["paused"] is False
    assert temporal.started == IN_ORDER  # resuming fills the pool at once


@pytest.mark.parametrize("cap", [3])
async def test_off_starts_nothing_and_run_next_starts_exactly_one(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    assert (await client.post("/api/v1/scheduler/off")).json()["on"] is False
    assert {r.reason for r in await start_all(app.state)} == {OFF}

    response = await client.post("/api/v1/scheduler/run-next")

    assert response.status_code == HTTPStatus.OK, response.text
    assert temporal.started == IN_ORDER[:1]
    acme = next(r for r in response.json() if r["pool"] == POOL)
    assert [r["workflow_id"] for r in acme["started"]] == IN_ORDER[:1]


@pytest.mark.parametrize("cap", [3])
@pytest.mark.usefixtures("sqlite_only")  # a Postgres advisory lock has no expiry
async def test_a_call_that_outran_its_lease_leaves_the_start_to_the_new_holder(
    app: FastAPI, temporal: FakeTemporal, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = scheduler.candidates

    async def slow(*args: object) -> list:
        found = await real(*args)  # type: ignore[arg-type]
        async with app.state.sessions() as session:  # the lease expires and another call takes the pool
            past = datetime.now(UTC) - timedelta(seconds=1)
            await session.execute(update(PoolLock).where(PoolLock.pool == POOL).values(expires_at=past))
            await session.commit()
        assert await PoolLease(app.state.sessions, POOL).acquire()
        return found

    monkeypatch.setattr(scheduler, "candidates", slow)
    result = await start_next(app.state, POOL)

    assert result.reason == LEASE_LOST
    assert temporal.started == []


async def _slot(client: AsyncClient, run_id: str, *, ask: bool) -> dict:
    response = await client.post(f"/api/v1/runs/{run_id}/slot", json={"ask": ask})
    assert response.status_code == HTTPStatus.OK, response.text
    return response.json()


async def test_a_run_waiting_gives_its_slot_to_a_task_and_gets_the_next_free_one_before_any_new_task(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    waiting = (await start_next(app.state, POOL)).started[0]  # cap 1: M2-01 holds the slot

    await _slot(client, waiting.run_id, ask=False)  # it waits for review: M2-02 takes the slot
    assert temporal.started == IN_ORDER[:2]
    asked = await _slot(client, waiting.run_id, ask=True)  # changes requested: it asks for a slot again
    assert (asked["holds_slot"], asked["wants_slot"]) == (False, True)
    preview = (await client.get("/api/v1/scheduler/preview")).json()
    assert [(r["request"]["run_id"], r["hold"]) for r in preview["requests"]] == [(waiting.run_id, "cap")]

    runs = (await client.get("/api/v1/runs")).json()
    second_id = next(r["id"] for r in runs if r["workflow_id"] == IN_ORDER[1])
    ended = {"status": "finished", "outcome": "succeeded", "ended_at": "2026-11-28T00:00:00Z"}
    await client.patch(f"/api/v1/runs/{second_id}", json=ended)

    assert temporal.signals == [(waiting.workflow_id, "slot_granted")]  # the freed slot went to the waiting run
    assert temporal.started == IN_ORDER[:2]  # and not to M1-02
    assert (await _slot(client, waiting.run_id, ask=True))["holds_slot"] is True  # a retried ask changes nothing
    assert (await start_next(app.state, POOL)).reason == "max_concurrent_runs 1 reached"


@pytest.mark.parametrize("cap", [2])
async def test_off_still_grants_a_slot_to_a_run_asking_for_one_but_starts_no_new_task(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    waiting = (await start_next(app.state, POOL)).started[0]
    assert (await client.post("/api/v1/scheduler/off")).json()["on"] is False
    await _slot(client, waiting.run_id, ask=False)  # it waits for review: off, nothing takes its slot
    assert temporal.started == IN_ORDER[:1]

    await _slot(client, waiting.run_id, ask=True)  # changes requested: it asks for a slot again

    async with app.state.sessions() as session:
        run = await session.get(Run, waiting.run_id)
        assert run is not None
        assert (run.holds_slot, run.wants_slot_at) == (True, None)  # granted though the scheduler is off
    assert temporal.signals == [(waiting.workflow_id, "slot_granted")]
    result = await start_next(app.state, POOL)
    assert (result.reason, result.started) == (OFF, [])  # a free slot left, but no new task while off
    assert temporal.started == IN_ORDER[:1]


@pytest.mark.usefixtures("temporal")
async def test_the_sync_pass_frees_the_slot_of_a_run_that_ended_holding_it(app: FastAPI) -> None:
    run = (await start_next(app.state, POOL)).started[0]
    async with app.state.sessions() as session:  # ended without its PATCH: a forced stop, a lost update
        await session.execute(update(Run).where(Run.id == run.run_id).values(status="finished", outcome="failed"))
        await session.commit()
    assert (await start_next(app.state, POOL)).reason == "max_concurrent_runs 1 reached"

    report = await sync_pass(app.state.settings, app.state.sessions, None, Deadline(60))

    assert report.freed == [run.run_id]
    assert (await start_next(app.state, POOL)).started  # the freed slot takes the next start
