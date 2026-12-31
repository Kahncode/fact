"""Run now in a quiet project: its run waits, open, until a runner serves the project again (`fact.api.waiting_starts`)."""

from collections.abc import Iterator
from datetime import timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest
from fact.api.auth import pool_tokens
from fact.api.scheduler import start_ready
from fact.api.sync.budget import Deadline
from fact.core.github import app as github_app
from fact.core.models import Project, Run
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from issues_env import PROJECT, write_issues_config
from mirror_github import FakeApp, MirrorGitHub
from pass_env import pass_projects
from routing_env import route_raises
from scheduler_env import FakeTemporal, connect_runner
from sqlalchemy import update
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError, RPCStatusCode

KEY = "gh:acme/app#1"
RELEASE = f"/api/v1/runner/projects/{PROJECT}/route-holds/release"


@pytest.fixture
def github() -> MirrorGitHub:
    fake = MirrorGitHub()
    fake.add(1, "fact:ready", "type:bug")
    return fake


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, github: MirrorGitHub) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: FakeApp(github))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def temporal(app: FastAPI) -> FakeTemporal:
    """Temporal, with the project quiet: no runner takes its `route` call until one serves it (`_served`)."""
    app.state.temporal = temporal = FakeTemporal()
    temporal.taken, temporal.route = False, lambda _task: TimeoutError()
    await connect_runner(app.state, f"{PROJECT}/local")
    async with app.state.sessions() as session:
        await session.execute(update(Project).where(Project.name == PROJECT).values(paused=True))
        await session.commit()
    return temporal


async def _run_now(client: AsyncClient, key: str = KEY) -> str:
    body = {"task_key": key, "project": PROJECT, "instructions": "Mind the tests"}
    response = await client.post("/api/v1/runs", json=body)
    assert (response.status_code, response.json()["workflow_type"]) == (HTTPStatus.CREATED, "")
    return response.json()["run_id"]


async def _run(app: FastAPI, run_id: str) -> Run:
    async with app.state.sessions() as session:
        return await session.get_one(Run, run_id)


async def _runner(app: FastAPI) -> dict[str, str]:
    async with app.state.sessions() as session:
        token = (await pool_tokens.create(session, f"{PROJECT}/local", "pc")).token
    return {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": "pc"}


async def _left_out(app: FastAPI, client: AsyncClient) -> None:
    """Have a runner's config round find the project quiet, so it stops serving it."""
    assert (await client.get("/api/v1/runner/projects", headers=await _runner(app))).json() == []


async def _served(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, answer: str | BaseException = "standard"
) -> None:
    """Have a runner make the project's version current, whose `route` answers `answer`."""
    temporal.taken, temporal.route = True, lambda _task: answer
    released = await client.post(RELEASE, json={"build_id": temporal.build_id}, headers=await _runner(app))
    assert released.status_code == HTTPStatus.OK


async def test_run_now_catches_the_project_up_then_starts_once_a_runner_serves_it(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    run_id = await _run_now(client)

    waiting = await _run(app, run_id)
    assert (waiting.status, waiting.holds_slot, temporal.started) == ("queued", False, [])
    project = (await client.get(f"/api/v1/projects/{PROJECT}")).json()
    assert (project["quiet"], project["open_runs"]) == (False, 1)
    keys = [t["key"] for t in (await client.get(f"/api/v1/projects/{PROJECT}/tasks")).json()["tasks"]]
    assert keys == [KEY]  # caught up: the issue was never read before

    await _served(app, client, temporal)

    run = await _run(app, run_id)
    assert temporal.started == [run.workflow_id]
    assert (run.workflow_type, run.pool, run.holds_slot, run.waiting_start) == (
        "standard",
        f"{PROJECT}/local",
        True,
        None,
    )
    _, spec = temporal.inputs[run.workflow_id]
    assert ([i.text for i in spec.instructions], spec.run_id) == (["Mind the tests"], run_id)


async def test_a_waiting_run_survives_a_sync_pass_and_stopping_it_ends_it(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    run_id = await _run_now(client)
    async with app.state.sessions() as session:  # older than a run Temporal may not know yet
        run = await session.get_one(Run, run_id)
        run.created_at -= timedelta(hours=1)
        await session.commit()

    report = await pass_projects(app.state, None, Deadline(60))
    assert (report.reconciled, (await _run(app, run_id)).status) == ([], "queued")

    assert (await client.post(f"/api/v1/runs/{run_id}/stop", json={})).status_code == HTTPStatus.ACCEPTED
    await _served(app, client, temporal)
    assert ((await _run(app, run_id)).outcome, temporal.started) == ("stopped", [])


async def test_a_waiting_run_its_route_refuses_ends_failed_and_tells_its_person(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    run_id = await _run_now(client)

    await _served(app, client, temporal, route_raises("no workflow for it"))

    run = await _run(app, run_id)
    assert (run.status, run.outcome, temporal.started) == ("finished", "failed", [])
    items = (await client.get("/api/v1/notifications", params={"project": PROJECT})).json()["items"]
    assert ("run_failed", "routing failed: no workflow for it") in [(i["notification_type"], i["body"]) for i in items]


async def test_a_second_start_waits_too_while_no_runner_serves_the_project_yet(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub, temporal: FakeTemporal
) -> None:
    github.add(2, "fact:ready", "type:bug")
    await _left_out(app, client)

    runs = [await _run_now(client), await _run_now(client, "gh:acme/app#2")]
    await _served(app, client, temporal)

    assert sorted(temporal.started) == sorted([(await _run(app, run_id)).workflow_id for run_id in runs])


async def test_a_start_after_resuming_waits_until_a_runner_serves_the_project_again(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub, temporal: FakeTemporal
) -> None:
    await _left_out(app, client)
    await client.post(f"/api/v1/projects/{PROJECT}/resume")

    run_id = await _run_now(client)
    github.add(2, "fact:ready", "type:bug")
    await pass_projects(app.state, FakeApp(github), Deadline(60))
    assert temporal.started == []

    await _served(app, client, temporal)  # the scheduler's own ready task starts then too, not at the next pass
    assert temporal.started == [(await _run(app, run_id)).workflow_id, "run-gh-acme-app-2-1"]

    github.add(3, "fact:ready", "type:bug")
    started = await client.post("/api/v1/runs", json={"task_key": "gh:acme/app#3", "project": PROJECT})
    assert started.json()["workflow_type"] == "standard"  # served: nothing to wait for


@pytest.fixture
def refusing(temporal: FakeTemporal, monkeypatch: pytest.MonkeyPatch) -> list[Exception]:
    """Return what Temporal raises for its next starts, in turn; it takes a start once none is left."""
    errors: list[Exception] = []
    take = temporal.start_workflow

    async def start(*args: Any, **kwargs: Any) -> None:  # noqa: ANN401 - Temporal's own arguments
        if errors:
            raise errors.pop(0)
        await take(*args, **kwargs)

    monkeypatch.setattr(temporal, "start_workflow", start)
    return errors


@pytest.mark.parametrize("error", [RPCError("down", RPCStatusCode.UNAVAILABLE, b""), RuntimeError("a bug")])
async def test_a_start_temporal_does_not_take_waits_again_and_is_retried(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, refusing: list[Exception], error: Exception
) -> None:
    run_id = await _run_now(client)
    refusing.append(error)

    await _served(app, client, temporal)
    run = await _run(app, run_id)
    assert (run.status, run.holds_slot, temporal.started) == ("queued", False, [])

    await start_ready(app.state, PROJECT)
    run = await _run(app, run_id)
    assert (run.status, run.holds_slot, temporal.started) == ("queued", True, [run.workflow_id])


async def test_a_start_that_timed_out_but_reached_temporal_never_starts_a_second_run(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, refusing: list[Exception]
) -> None:
    run_id = await _run_now(client)
    refusing.append(RPCError("timed out", RPCStatusCode.DEADLINE_EXCEEDED, b""))
    await _served(app, client, temporal)
    refusing.append(WorkflowAlreadyStartedError("run-gh-acme-app-1-1", "standard"))

    await start_ready(app.state, PROJECT)

    run = await _run(app, run_id)
    assert (run.status, run.holds_slot, run.waiting_start, temporal.started) == ("queued", True, None, [])


async def test_a_waiting_run_whose_id_is_taken_in_temporal_starts_as_a_run_of_the_next_id(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, refusing: list[Exception]
) -> None:
    run_id = await _run_now(client)
    refusing.append(WorkflowAlreadyStartedError("run-gh-acme-app-1-1", "standard"))

    await _served(app, client, temporal)

    run = await _run(app, run_id)
    assert (run.status, run.outcome, temporal.started) == ("finished", "failed", ["run-gh-acme-app-1-2"])
    _, spec = temporal.inputs["run-gh-acme-app-1-2"]
    assert [i.text for i in spec.instructions] == ["Mind the tests"]


async def test_a_waiting_run_whose_workflow_reports_waits_no_more(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, refusing: list[Exception]
) -> None:
    run_id = await _run_now(client)
    refusing.append(RPCError("timed out", RPCStatusCode.DEADLINE_EXCEEDED, b""))
    await _served(app, client, temporal)

    await client.patch(f"/api/v1/runs/{run_id}", json={"status": "running"})

    run = await _run(app, run_id)
    assert (run.status, run.holds_slot, run.waiting_start) == ("running", True, None)
