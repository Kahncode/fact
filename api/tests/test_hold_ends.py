"""
A hold that ends by itself (`scheduling.md`): the first heartbeat after a pause's end, or 00:00 UTC, starts work again.

Acme's runners advertise free slots before and after the end, so no capacity comes back: only the end wakes it. The
clock is far in the future, where the runners count as connected for the parts that read the real time.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api import pool_pauses
from fact.api.auth import pool_tokens
from fact.api.scheduler import start_next
from fact.api.sync.budget import Deadline
from fact.api.sync.run import sync_pass
from fact.core.enums import StepStatus
from fact.core.models import Step
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import FakeApp
from scheduler_env import FakeTemporal, connect_runner, declare_pools, write_config
from sqlalchemy import event
from task_repo import PROJECT

LOCAL, CLOUD = "acme/local", "acme/cloud"
MIDNIGHT = datetime(2099, 12, 18, tzinfo=UTC)
NOON = MIDNIGHT + timedelta(hours=12)
BEAT = timedelta(seconds=30)


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    found = Clock(NOON)
    for module in ("pool_pauses", "budgets", "routers.runner_heartbeat"):
        monkeypatch.setattr(f"fact.api.{module}.utcnow", found)
    return found


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    declare_pools(checkout, "{name: cloud}", "{name: local, max_concurrent_runs: 3}")
    config = write_config(tmp_path, checkout)
    project = checkout / ".fact" / "project.yaml"
    project.write_text(project.read_text(encoding="utf-8") + "budget_usd_per_day: 10\n", encoding="utf-8")
    monkeypatch.setenv(CONFIG_VAR, str(config))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def temporal(app: FastAPI, acme_app: FakeApp) -> FakeTemporal:
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))  # type: ignore[arg-type]
    app.state.temporal = FakeTemporal()
    return app.state.temporal


class Runner:
    """A machine serving `pools`, each with a token of its own, that always advertises one free slot on each."""

    def __init__(self, app: FastAPI, client: AsyncClient, machine: str, *pools: str) -> None:
        self.app, self.client, self.machine, self.pools = app, client, machine, pools
        self.tokens: list[str] = []

    async def beat(self) -> None:
        if not self.tokens:
            async with self.app.state.sessions() as session:
                self.tokens = [(await pool_tokens.create(session, p, self.machine)).token for p in self.pools]
        headers = {"Authorization": f"Bearer {self.tokens[0]}", "X-Fact-Machine-Id": self.machine}
        headers["X-Fact-Pool-Tokens"] = ",".join(self.tokens)
        body = {"machine_id": self.machine, "pools": [{"pool": p, "slots": 1, "free": 1} for p in self.pools]}
        response = await self.client.put("/api/v1/runner/heartbeat", json=body, headers=headers)
        assert response.status_code == HTTPStatus.OK, response.text


async def _pause(app: FastAPI, pool: str, until: datetime) -> None:
    async with app.state.sessions() as session:
        await pool_pauses.set_pause(session, pool, until, "five_hour 91%", "runner m1", only_later=True)


async def _spend_budget(app: FastAPI, run_id: str, at: datetime) -> None:
    step = {"stage_id": "implement-1", "executor": "agent", "status": StepStatus.FINISHED, "harness": "claude"}
    async with app.state.sessions() as session:
        session.add(Step(run_id=run_id, cost_usd=Decimal(10), ended_at=at, **step))
        await session.commit()


@pytest.mark.parametrize(("held_by", "end"), [("pause", NOON), ("budget", MIDNIGHT)])
async def test_the_first_heartbeat_after_a_holds_end_grants_the_waiting_run_and_starts_the_next_task_once(  # noqa: PLR0913, PLR0917
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, clock: Clock, held_by: str, end: datetime
) -> None:
    first, second = Runner(app, client, "m1", LOCAL), Runner(app, client, "m2", LOCAL)
    clock.now = end - timedelta(minutes=1)
    for machine in ("m1", "m2"):  # connected already: no heartbeat below brings capacity back
        await connect_runner(app.state, LOCAL, free=1, machine=machine, seen=clock.now)
    run = (await start_next(app.state, PROJECT)).started[0]
    if held_by == "pause":
        await _pause(app, LOCAL, end)
    else:
        await _spend_budget(app, run.run_id, clock.now)
    await client.post(f"/api/v1/runs/{run.run_id}/slot", json={"ask": False})
    await client.post(f"/api/v1/runs/{run.run_id}/slot", json={"ask": True})
    clock.now = end - timedelta(seconds=10)
    await first.beat()
    await second.beat()
    assert (temporal.signals, temporal.started) == ([], [run.workflow_id])  # held until the end

    clock.now = end + timedelta(seconds=20)
    await first.beat()
    assert temporal.signals == [(run.workflow_id, "slot_granted")]
    assert temporal.started == [run.workflow_id, "run-gh-acme-app-5-1"]

    for _ in range(2):  # free slots again and #6 is ready, under the cap of 3: another call would start it
        await second.beat()
        await first.beat()
        clock.now += BEAT
    assert temporal.started == [run.workflow_id, "run-gh-acme-app-5-1"]


@pytest.fixture
def woken(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record the projects a heartbeat calls `start_ready` for, in place of the call."""
    found: list[str] = []

    async def record(_state: object, project: str) -> None:
        found.append(project)

    monkeypatch.setattr("fact.api.routers.runner_heartbeat.start_ready", record)
    return found


async def test_a_pause_moved_later_before_its_end_wakes_its_project_at_the_new_end_alone(
    app: FastAPI, client: AsyncClient, clock: Clock, woken: list[str]
) -> None:
    runner = Runner(app, client, "m1", LOCAL)
    await runner.beat()
    woken.clear()  # its capacity came
    await _pause(app, LOCAL, NOON + timedelta(seconds=40))
    await _pause(app, LOCAL, NOON + timedelta(seconds=100))

    woke_at = []
    for seconds in (30, 60, 90, 120, 150):
        clock.now = NOON + timedelta(seconds=seconds)
        await runner.beat()
        woke_at += [seconds] * len(woken)
        woken.clear()

    assert woke_at == [120]


async def test_a_heartbeat_reads_the_pauses_of_all_its_pools_at_once(
    app: FastAPI, client: AsyncClient, clock: Clock, woken: list[str]
) -> None:
    runner = Runner(app, client, "m1", LOCAL, CLOUD)
    await runner.beat()
    woken.clear()
    for pool in (LOCAL, CLOUD):
        await _pause(app, pool, NOON + timedelta(seconds=10))
    clock.now += BEAT
    found: list[str] = []

    def record(_conn: object, _cursor: object, statement: str, *_: object) -> None:
        found.append(statement)

    engine = app.state.sessions.kw["bind"].sync_engine
    event.listen(engine, "before_cursor_execute", record)
    try:
        await runner.beat()
    finally:
        event.remove(engine, "before_cursor_execute", record)

    assert woken == [PROJECT]
    assert len([s for s in found if "pool_pauses" in s]) == 1, found
