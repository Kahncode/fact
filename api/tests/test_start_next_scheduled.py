"""
`start_next` on scheduled tasks: a due one starts like any ready task, and its run consumes the fire.

It runs on the workflow its file names; one not due, held, paused or with a run in progress is not started and stays
as it was.

acme's checkout declares `nightly` (a prompt file, the urgent priority so it goes before acme's issues) and the
task sync mirrors it; a test marks it due as a fire would. Temporal is a fake that records each start.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fact.api.mirror import store
from fact.api.scheduler import start_next
from fact.api.sync.budget import Deadline
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.task_mirror_models import MirroredTask
from fact.core.types import RunInput
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import FakeApp
from pass_env import sync_pass
from scheduler_env import FakeTemporal, add_run, connect_runner, write_config
from sqlalchemy import select, update
from task_repo import PROJECT, write
from temporalio.service import RPCError, RPCStatusCode

KEY = f"fact:{PROJECT}/nightly"
RUN = "run-fact-acme-nightly-1"
PROMPT = "Tidy the dependencies.\n"
SCHEDULE = "title: Nightly\ncron: '0 3 * * *'\nworkflow: maintenance\nprompt: nightly\npriority: urgent\n"
FIRED = datetime(2026, 11, 30, 3, 0, tzinfo=UTC)


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    write(checkout, {".fact/schedules/nightly.yaml": SCHEDULE, ".fact/prompts/nightly.md": PROMPT})
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, checkout, pool_cap=1)))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def temporal(app: FastAPI, acme_app: FakeApp) -> FakeTemporal:
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))
    app.state.temporal = FakeTemporal()
    await connect_runner(app.state)
    return app.state.temporal


async def _set_due(app: FastAPI, due: datetime | None = FIRED, labels: list[str] | None = None) -> None:
    async with app.state.sessions() as session:
        row = await store.find(session, KEY)
        assert row is not None
        row.due_since = due
        if labels is not None:
            row.labels = labels
        await session.commit()


async def _due_since(app: FastAPI) -> datetime | None:
    async with app.state.sessions() as session:
        row = await store.find(session, KEY)
        assert row is not None
        return row.due_since


async def _run(app: FastAPI, workflow_id: str) -> Run:
    async with app.state.sessions() as session:
        run = await session.scalar(select(Run).where(Run.workflow_id == workflow_id))
        assert run is not None
        return run


async def test_a_due_scheduled_task_starts_once_on_its_named_workflow(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await _set_due(app)

    first = await start_next(app.state, PROJECT)

    assert [r.workflow_id for r in first.started] == [RUN]
    wf_type, spec = temporal.inputs[RUN]
    assert isinstance(spec, RunInput)
    assert (wf_type, spec.task.body, spec.repos[0].branch) == ("maintenance", PROMPT, "fact/fact-acme-nightly-1")
    assert "fact:acme/nightly" not in [t.key for t in temporal.routed]  # it names its workflow: never routed
    assert temporal.pins[RUN] is None  # so its run starts on the current version
    run = await _run(app, RUN)
    assert (run.workflow_type, run.started_by) == ("maintenance", "scheduler")
    assert await _due_since(app) is None  # the run consumed the fire

    ended = {"status": "finished", "outcome": "succeeded", "ended_at": "2026-11-30T04:00:00Z"}
    assert (await client.patch(f"/api/v1/runs/{run.id}", json=ended)).status_code == HTTPStatus.OK
    await start_next(app.state, PROJECT)

    assert [w for w in temporal.started if "nightly" in w] == [RUN]  # the freed slot went to an issue


async def test_a_scheduled_task_that_missed_fires_while_paused_runs_once_on_resume(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await client.post(f"/api/v1/projects/{PROJECT}/pause")
    async with app.state.sessions() as session:  # three days ago: its cron fired at least twice since
        await session.execute(update(Project).values(paused_at=utcnow() - timedelta(days=3)))
        await session.execute(update(MirroredTask).values(created_at=FIRED))
        await session.commit()

    await client.post(f"/api/v1/projects/{PROJECT}/resume")

    assert temporal.started == [RUN]
    assert await _due_since(app) is None
    await client.post(f"/api/v1/projects/{PROJECT}/resume")  # resumed already: nothing is owed again
    assert await _due_since(app) is None


async def test_a_scheduled_task_not_due_starts_only_with_run_now(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    assert (await start_next(app.state, PROJECT)).started[0].workflow_id == "run-gh-acme-app-4-1"
    scheduled = await client.post("/api/v1/runs", json={"task_key": KEY, "scheduled": True})
    assert scheduled.status_code == HTTPStatus.CONFLICT  # a stale mirror never makes the scheduler start it
    assert "is not due" in scheduled.json()["detail"]

    response = await client.post("/api/v1/runs", json={"task_key": KEY})

    assert response.status_code == HTTPStatus.CREATED, response.text
    assert (response.json()["workflow_type"], (await _run(app, RUN)).started_by) == ("maintenance", "person")
    assert temporal.started == ["run-gh-acme-app-4-1", RUN]


async def test_run_now_consumes_the_fire(app: FastAPI, client: AsyncClient, temporal: FakeTemporal) -> None:
    await _set_due(app)

    response = await client.post("/api/v1/runs", json={"task_key": KEY, "project": PROJECT})

    assert response.status_code == HTTPStatus.CREATED, response.text
    assert temporal.started == [RUN]
    assert await _due_since(app) is None


async def test_a_scheduled_task_temporal_does_not_start_is_due_again(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _set_due(app)
    monkeypatch.setattr(
        temporal, "start_workflow", AsyncMock(side_effect=RPCError("down", RPCStatusCode.UNAVAILABLE, b""))
    )

    response = await client.post("/api/v1/runs", json={"task_key": KEY, "scheduled": True})

    assert response.status_code == HTTPStatus.BAD_GATEWAY, response.text
    assert await _due_since(app) == FIRED


@pytest.mark.parametrize("why", ["held", "paused", "running"])
async def test_a_due_scheduled_task_that_cannot_run_is_not_started_and_stays_due(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, why: str
) -> None:
    await _set_due(app, labels=["fact:needs-human"] if why == "held" else None)
    if why == "paused":
        await client.post(f"/api/v1/projects/{PROJECT}/pause")
    if why == "running":
        await add_run(client, 1, KEY)

    await start_next(app.state, PROJECT)

    assert not [w for w in temporal.started if "nightly" in w]
    assert await _due_since(app) == FIRED
    if why == "paused":  # held as the project's other tasks are, and shown so
        preview = (await client.get("/api/v1/scheduler/preview")).json()
        assert {(p["task"]["task_key"], p["hold"]) for p in preview["tasks"] if "nightly" in p["task"]["task_key"]} == {
            (KEY, "paused")
        }
