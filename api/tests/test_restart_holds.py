"""
A restart is the factory's start, not a person's: a pause, the daily budget, the cap and the capacity hold its run.

A breaking upgrade stops acme's and beta's runs (`fact.api.breaking_upgrade`) and their tasks start again once each
project is served (`fact.api.upgrade_restarts`), each on its own pool, capped at 2; the lost run's restart is in `test_lost_runs.py`. No worker runs: Temporal is a fake recording
each start and each slot granted, and a test ends a run by recording it.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest
from fact.api import breaking_upgrade, upgrade_restarts
from fact.api.scheduler import start_next, start_ready
from fact.api.sync.budget import Deadline
from fact.api.sync.run import sync_pass
from fact.core.artifacts import handoff_key
from fact.core.enums import StepStatus
from fact.core.model_columns import utcnow
from fact.core.models import Run, Step
from fact.core.scheduler import Hold
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.types import RunInput
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import FakeApp, MirrorGitHub
from scheduler_env import (
    BETA,
    BETA_POOL,
    POOL,
    FakeHandle,
    FakeTemporal,
    beta_tasks,
    connect_runner,
    set_due,
    write_config,
)
from sqlalchemy import update
from task_repo import PROJECT
from upgrade_env import Deployments

FIRST, RESTART = "run-gh-acme-app-4-1", "run-gh-acme-app-4-2"
BETA_RESTART = f"run-fact-{BETA}-a-2"
GRANTED = "slot_granted"
NOON = datetime(2026, 12, 17, 12, tzinfo=UTC)


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class Handle(FakeHandle):
    async def cancel(self, *, reason: str) -> None:
        """Take the stop: the test records the run's end."""


class Temporal(FakeTemporal):
    def __init__(self, sha: str) -> None:
        super().__init__()
        self.workflow_service = Deployments(sha)  # each project's runner made the API's version current

    def get_workflow_handle(self, workflow_id: str) -> Handle:
        return Handle(self, workflow_id)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    found = Clock(NOON)
    monkeypatch.setattr("fact.api.budgets.utcnow", found)
    monkeypatch.setattr("fact.api.pool_pauses.utcnow", found)
    return found


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    config = write_config(tmp_path, checkout, pool_cap=2, beta=beta_tasks(tmp_path / BETA))
    project = checkout / ".fact" / "project.yaml"
    project.write_text(project.read_text(encoding="utf-8") + "budget_usd_per_day: 10\n", encoding="utf-8")
    monkeypatch.setenv(CONFIG_VAR, str(config))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def temporal(app: FastAPI, acme_app: FakeApp) -> Temporal:
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))  # type: ignore[arg-type]
    app.state.temporal = Temporal(app.state.factory_version[0])
    await connect_runner(app.state)
    await connect_runner(app.state, BETA_POOL, machine="m2")
    return app.state.temporal


async def _stop(app: FastAPI, client: AsyncClient, *projects: str) -> list[str]:
    """Start a run of each project, then have a breaking upgrade stop it; return their ids."""
    runs = [(await start_next(app.state, project)).started[0].run_id for project in projects]
    await breaking_upgrade.prepare(app.state, "b" * 40, "a" * 40, ["API_COMPAT"])
    for run_id in runs:
        at = datetime.now(UTC).isoformat()
        ended = {"status": "finished", "outcome": "stopped", "started_at": at, "ended_at": at}
        assert (await client.patch(f"/api/v1/runs/{run_id}", json=ended)).status_code == HTTPStatus.OK
    return runs


async def _served(app: FastAPI) -> None:
    """Each project's runner says it serves the API's version: its stopped tasks start again, then its pool fills."""
    await upgrade_restarts.serve(app.state, ["acme", BETA])


async def _restart(app: FastAPI) -> None:
    """End the upgrade, whose tasks start again and whose projects' pools then fill."""
    await breaking_upgrade.withdraw(app.state)
    await _served(app)


async def _pause(client: AsyncClient, clock: Clock, *, minutes: int = 10) -> None:
    body = {"until": (clock.now + timedelta(minutes=minutes)).isoformat(), "reason": "five_hour 91%"}
    response = await client.put(f"/api/v1/pools/{POOL}/pause", json=body)
    assert response.status_code == HTTPStatus.OK, response.text


async def _run(client: AsyncClient, workflow_id: str) -> dict[str, Any]:
    return next(r for r in (await client.get("/api/v1/runs")).json() if r["workflow_id"] == workflow_id)


async def test_a_restart_during_a_pause_waits_with_its_branch_and_note_and_a_persons_start_does_not(
    app: FastAPI, client: AsyncClient, temporal: Temporal, clock: Clock
) -> None:
    (stopped,) = await _stop(app, client, PROJECT)
    app.state.artifacts.put_bytes(handoff_key(stopped), b"half done")
    await _pause(client, clock)

    await _restart(app)

    row = await _run(client, RESTART)
    assert (row["started_by"], row["trigger"]) == ("scheduler", "restart")
    assert row["pool_hold"]["held_by"] == "pool_pause"
    hold = (await client.get(f"/api/v1/runs/{row['id']}/pool-hold")).json()["hold"]
    assert hold == row["pool_hold"]  # its first runner step waits too, created during the pause as it was
    spec, first = temporal.inputs[RESTART][1], temporal.inputs[FIRST][1]
    assert isinstance(spec, RunInput)
    assert isinstance(first, RunInput)
    assert (spec.started_by, spec.starts_without_slot) == ("scheduler", True)  # its end notifies as the scheduler's
    assert (spec.repos, spec.handoff_ref) == (first.repos, handoff_key(stopped))  # its branch, so its PR
    mine = await client.post("/api/v1/runs", json={"task_key": "gh:acme/app#6"})
    assert (await _run(client, mine.json()["workflow_id"]))["pool_hold"] is None
    assert temporal.inputs[mine.json()["workflow_id"]][1].starts_without_slot is False  # type: ignore[attr-defined]
    assert temporal.signals == []

    clock.now += timedelta(minutes=11)  # the pause ended
    await start_ready(app.state, PROJECT)

    assert temporal.signals == [(RESTART, GRANTED)]
    assert (await _run(client, RESTART))["pool_hold"] is None


async def test_a_restart_lifts_the_hold_its_runs_stop_added(
    app: FastAPI, client: AsyncClient, temporal: Temporal, acme_github: MirrorGitHub
) -> None:
    await _stop(app, client, PROJECT)
    acme_github.add(4, "fact:ready", "fact:needs-human")  # the stopped run held its task

    await _restart(app)

    assert RESTART in temporal.started
    assert "fact:needs-human" not in acme_github.issues[4].labels


async def test_a_restart_waits_for_the_next_day_once_its_project_spent_its_budget(
    app: FastAPI, client: AsyncClient, temporal: Temporal, clock: Clock
) -> None:
    (stopped,) = await _stop(app, client, PROJECT)
    spent = {"stage_id": "implement", "executor": "agent", "harness": "claude", "cost_usd": Decimal(11)}
    async with app.state.sessions() as session:
        session.add(Step(run_id=stopped, status=StepStatus.FINISHED, ended_at=NOON - timedelta(hours=1), **spent))
        await session.commit()

    await _restart(app)

    assert (await _run(client, RESTART))["pool_hold"]["held_by"] == "daily_budget"
    assert temporal.signals == []
    clock.now = datetime(2026, 12, 18, tzinfo=UTC)
    await start_ready(app.state, PROJECT)
    assert temporal.signals == [(RESTART, GRANTED)]


async def test_a_pause_holds_only_the_restarts_of_its_own_pool(
    app: FastAPI, client: AsyncClient, temporal: Temporal, clock: Clock
) -> None:
    await set_due(app, f"fact:{BETA}/a")
    await _stop(app, client, PROJECT, BETA)
    await _pause(client, clock)

    await _restart(app)

    assert temporal.started[-2:] == [RESTART, BETA_RESTART]
    assert temporal.signals == [(BETA_RESTART, GRANTED)]


@pytest.mark.usefixtures("clock")
async def test_a_restart_waits_for_a_slot_under_the_cap_and_for_a_free_runner_before_any_new_task(
    app: FastAPI, client: AsyncClient, temporal: Temporal
) -> None:
    await _stop(app, client, PROJECT)
    await breaking_upgrade.withdraw(app.state)
    mine = [(await client.post("/api/v1/runs", json={"task_key": f"gh:acme/app#{n}"})).json()["run_id"] for n in (5, 6)]
    await _served(app)
    assert temporal.signals == []  # the two runs a person started fill the cap
    assert (await _run(client, RESTART))["pool_hold"] is None  # it waits for a slot, on no hold

    await connect_runner(app.state, free=0)
    ended = {"status": "finished", "outcome": "succeeded", "ended_at": datetime.now(UTC).isoformat()}
    await client.patch(f"/api/v1/runs/{mine[0]}", json=ended)
    assert (await start_next(app.state, PROJECT)).granted == []  # under the cap, no runner is free
    request = (await client.get("/api/v1/scheduler/preview")).json()["requests"][0]
    assert request["hold"] == Hold.RUNNERS

    await connect_runner(app.state, free=1)
    await start_ready(app.state, PROJECT)
    assert temporal.signals == [(RESTART, GRANTED)]
    await client.patch(f"/api/v1/runs/{mine[1]}", json=ended)
    assert (
        await start_next(app.state, PROJECT)
    ).reason == f"the runners of pool {POOL} have no free slot"  # it took it


@pytest.mark.usefixtures("clock")
async def test_a_grant_whose_run_withdrew_and_asked_again_meanwhile_leaves_the_new_request_to_the_next_grant(
    app: FastAPI, client: AsyncClient, temporal: Temporal, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _stop(app, client, PROJECT)
    await connect_runner(app.state, free=0)  # the restart waits
    await _restart(app)
    run_id = (await _run(client, RESTART))["id"]
    signal = Handle.signal

    async def ask_again(handle: Handle, name: str, arg: object) -> None:
        await signal(handle, name, arg)
        monkeypatch.setattr(Handle, "signal", signal)
        async with app.state.sessions() as session:  # as `POST /runs/{id}/slot`: given back, then asked for
            await session.execute(update(Run).where(Run.id == run_id).values(wants_slot_at=utcnow()))
            await session.commit()

    monkeypatch.setattr(Handle, "signal", ask_again)
    await connect_runner(app.state, free=2)  # one for the new task the first call may start instead
    assert (await start_next(app.state, PROJECT)).granted == []
    assert (await start_next(app.state, PROJECT)).granted == [run_id]
    assert temporal.signals == [(RESTART, GRANTED)] * 2
