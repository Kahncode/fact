"""
A project's daily budget (`runner-pools.md`, Budgets): at its limit, it starts nothing and its runs going hold.

They hold alone in its pools, until 00:00 UTC or an admin's Lift for today; at 80% its Inbox gets one warning a day.

Acme (`budget_usd_per_day: 10`, its own pool capped at 2) and beta (no budget, its own pool) are registered; the steps
of acme's run are written with the costs a harness reported. Temporal is a fake recording each start and signal.
"""

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api.project_problem_inbox import keep_project
from fact.api.scheduler import start_next, start_ready
from fact.api.sync.budget import Deadline
from fact.core.audit_models import AuditEntry
from fact.core.enums import NotificationType, StepStatus
from fact.core.models import Notification, Project, Step
from fact.core.scheduler import Hold
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from mirror_github import FakeApp
from pass_env import sync_pass
from people import admin_cookie, cookie_headers
from scheduler_env import BETA, BETA_POOL, FakeTemporal, beta_tasks, connect_runner, set_due, write_config
from sqlalchemy import func, select
from task_repo import PROJECT

NOON = datetime(2026, 12, 17, 12, tzinfo=UTC)


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    found = Clock(NOON)
    monkeypatch.setattr("fact.api.budgets.utcnow", found)
    return found


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    config = write_config(tmp_path, acme_home, pool_cap=2, beta=beta_tasks(tmp_path / BETA))
    project = acme_home / ".fact" / "project.yaml"
    project.write_text(project.read_text(encoding="utf-8") + "budget_usd_per_day: 10\n", encoding="utf-8")
    monkeypatch.setenv(CONFIG_VAR, str(config))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def temporal(app: FastAPI, acme_app: FakeApp) -> FakeTemporal:
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))
    app.state.temporal = FakeTemporal()
    await connect_runner(app.state)
    await connect_runner(app.state, BETA_POOL, machine="m2")
    return app.state.temporal


@pytest.fixture
async def admin(app: FastAPI) -> AsyncIterator[AsyncClient]:
    headers = cookie_headers(await admin_cookie(app), "http://test")
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test", headers=headers) as c:
        yield c


async def _spend(
    app: FastAPI, run_id: str, *costs: Decimal | None, at: datetime, script_model: str | None = None
) -> None:
    """Record finished agent steps of the run, or a script's that called `script_model`, each with its cost."""
    async with app.state.sessions() as session:
        for n, cost in enumerate(costs):
            session.add(
                Step(
                    run_id=run_id,
                    stage_id=f"implement-{at:%d%H%M%S}-{n}",
                    executor="agent" if script_model is None else "shell",
                    status=StepStatus.FINISHED,
                    harness="claude" if script_model is None else None,
                    served_model=script_model,
                    cost_usd=cost,
                    ended_at=at,
                )
            )
        await session.commit()


async def _held_run(app: FastAPI, client: AsyncClient, clock: Clock) -> tuple[str, str]:
    """Start acme's #4, spend the budget in it, and have it ask for its slot back: return its run and workflow ids."""
    started = (await start_next(app.state, PROJECT)).started[0]
    await _spend(app, started.run_id, Decimal(4), None, at=clock.now - timedelta(minutes=5))
    await _spend(app, started.run_id, Decimal(6), None, at=clock.now - timedelta(minutes=4), script_model="acme/judge")
    hold = (await client.get(f"/api/v1/runs/{started.run_id}/pool-hold")).json()["hold"]
    assert (hold["held_by"], hold["paused_until"][:10]) == ("daily_budget", "2026-12-18")  # its next runner step waits
    await client.post(f"/api/v1/runs/{started.run_id}/slot", json={"ask": False})
    await client.post(f"/api/v1/runs/{started.run_id}/slot", json={"ask": True})
    return started.run_id, started.workflow_id


async def test_a_project_at_its_limit_starts_nothing_and_holds_its_runs_while_another_project_goes_on(
    app: FastAPI, client: AsyncClient, admin: AsyncClient, temporal: FakeTemporal, clock: Clock
) -> None:
    run_id, workflow_id = await _held_run(app, client, clock)

    result = await start_next(app.state, PROJECT)
    tasks = {t["key"]: t for t in (await client.get(f"/api/v1/projects/{PROJECT}/tasks")).json()["tasks"]}
    await set_due(app, f"fact:{BETA}/a")
    other = await start_next(app.state, BETA)
    spend = (await admin.get(f"/api/v1/projects/{PROJECT}")).json()["spend"]
    problems = (await client.get(f"/api/v1/projects/{PROJECT}/problems")).json()

    assert (result.granted, result.started, temporal.signals) == ([], [], [])  # a free slot, and nothing took it
    assert tasks["gh:acme/app#5"]["hold"] == Hold.BUDGET
    assert [s.workflow_id for s in other.started] == [f"run-fact-{BETA}-a-1"]  # beta has no budget: it goes on
    assert (Decimal(spend["spent_usd"]), spend["unknown_steps"], spend["held"]) == (Decimal(10), 2, True)
    assert problems[0]["case"] == "budget_reached"

    lifted = await admin.post(f"/api/v1/projects/{PROJECT}/budget/lift")
    await start_ready(app.state, PROJECT)

    assert lifted.status_code == HTTPStatus.OK, lifted.text
    assert lifted.json()["held"] is False
    assert temporal.signals == [(workflow_id, "slot_granted")]  # the held run first, then the free slot's new task
    assert temporal.started[-1] == "run-gh-acme-app-5-1"
    assert (await client.get(f"/api/v1/runs/{run_id}/pool-hold")).json()["hold"] is None
    async with app.state.sessions() as session:
        actions = list(await session.scalars(select(AuditEntry.action)))
    assert actions == ["project.budget_lift"]


async def test_the_hold_ends_at_00_00_utc_at_the_next_scheduling_pass(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, clock: Clock
) -> None:
    _, workflow_id = await _held_run(app, client, clock)
    await start_ready(app.state, PROJECT)
    assert temporal.signals == []

    clock.now = datetime(2026, 12, 18, tzinfo=UTC)  # a new day: the spend counts from 0
    await start_ready(app.state, PROJECT)

    assert temporal.signals == [(workflow_id, "slot_granted")]


async def test_the_80_percent_warning_is_sent_once_a_day(
    app: FastAPI,
    temporal: FakeTemporal,  # noqa: ARG001 - the synced mirror and a runner: #4 starts
    clock: Clock,
) -> None:
    run_id = (await start_next(app.state, PROJECT)).started[0].run_id
    await _spend(app, run_id, Decimal(8), at=clock.now - timedelta(hours=1))

    async def warnings() -> int:
        async with app.state.sessions() as session:
            project = await session.scalar(select(Project).where(Project.name == PROJECT))
            assert project is not None
            await keep_project(app.state.settings, session, project)
            query = select(func.count()).where(Notification.notification_type == NotificationType.BUDGET_WARNING)
            return int(await session.scalar(query) or 0)

    assert await warnings() == 1
    assert await warnings() == 1  # the next pass, the same day: no second one
    clock.now += timedelta(days=1)
    await _spend(app, run_id, Decimal(9), at=clock.now - timedelta(hours=1))
    assert await warnings() == 2  # noqa: PLR2004 - one more, the next day
