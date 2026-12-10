"""New task, Plan and a session task's life: a commit closes it, a draft keeps it open, Resume planning (`planning_env`)."""

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api.mirror import store
from fact.api.mirror.compute import is_ready
from fact.core.conversation_models import TaskMessage
from fact.core.enums import NotificationType
from fact.core.models import Notification, Run
from fact.core.settings import Settings, reset_settings
from fact.core.types import SavedSession
from fastapi import FastAPI
from httpx import AsyncClient
from planning_env import (
    ISSUE,
    MESSAGE,
    PROPOSAL,
    FakeGitHub,
    FakeTemporal,
    add_output,
    discard,
    fake_github,
    new_task,
    plan,
    planner_settings,
    planning_app,
    task_row,
)
from run_start_env import finish, start
from sqlalchemy import select
from task_repo import PROJECT, TASK_REPO
from temporalio.service import RPCError, RPCStatusCode


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    yield planner_settings(tmp_path, checkout, monkeypatch)
    reset_settings()


@pytest.fixture
def temporal() -> FakeTemporal:
    return FakeTemporal()


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    return fake_github(monkeypatch)


@pytest.fixture
async def app(settings: Settings, temporal: FakeTemporal) -> AsyncIterator[FastAPI]:
    async with planning_app(settings, temporal) as application:
        yield application


async def test_new_task_creates_a_session_task_and_starts_its_planning_run_past_the_pools_cap(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    assert (await start(client, task_key=ISSUE)).status_code == HTTPStatus.CREATED  # the pool's one slot

    new = await new_task(client)

    assert new["key"] == f"fact:{PROJECT}/plan-1"
    assert new["run"]["workflow_type"] == "plan"
    wf_type, spec = temporal.started[-1]
    assert (wf_type, spec.task.key, spec.task.body) == ("plan", new["key"], MESSAGE)
    assert [t.key for t in temporal.routed] == [ISSUE]  # Run now routed; planning never does
    async with app.state.sessions() as session:
        row = await store.find(session, new["key"])
        assert row is not None
        assert (row.body, row.title, row.state) == (MESSAGE, "Let people export their runs as CSV.", "open")
        assert not is_ready(row)  # a session task never queues
        run = await session.get(Run, new["run"]["run_id"])
        assert run is not None
        assert run.trigger == "plan"
    assert (await new_task(client))["key"] == f"fact:{PROJECT}/plan-2"
    refused = await start(client, task_key=new["key"])  # Run now: a session task runs nothing but its planning
    assert refused.status_code == HTTPStatus.CONFLICT


async def test_plan_starts_the_planning_workflow_and_is_refused_while_the_task_has_a_run(
    client: AsyncClient, temporal: FakeTemporal
) -> None:
    first = await plan(client, ISSUE)

    assert first.status_code == HTTPStatus.CREATED, first.text
    assert temporal.started[-1][0] == "plan"
    again = await plan(client, ISSUE)
    assert again.status_code == HTTPStatus.CONFLICT
    assert "already has an active run" in again.json()["detail"]


async def test_a_stopped_session_keeps_its_draft_and_resume_planning_restores_its_agent_session(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    stopped = await new_task(client)
    run_id = stopped["run"]["run_id"]
    saved = {"run_id": run_id, "stage_id": "plan", "session_id": "s-1"}
    await add_output(app, run_id, "proposal", PROPOSAL)
    await add_output(app, run_id, "session", saved)
    async with app.state.sessions() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        session.add(  # the idle stop's `draft_saved`
            Notification(
                project_id=run.project_id,
                run_id=run_id,
                notification_type=NotificationType.DRAFT_SAVED,
                severity="info",
                title="Draft plan saved",
                dedupe_key=f"{run_id}:draft_saved",
            )
        )
        await session.commit()
    await finish(client, run_id, "stopped")
    assert (await task_row(app, stopped["key"]))[:2] == ("open", None)  # it holds a draft
    listed = (await client.get(f"/api/v1/projects/{PROJECT}/tasks")).json()
    assert stopped["key"] in [t["key"] for t in listed]

    resumed = await plan(client, stopped["key"])  # Resume planning

    assert resumed.status_code == HTTPStatus.CREATED, resumed.text
    assert resumed.json()["key"] == stopped["key"]
    spec = temporal.started[-1][1]
    assert (spec.task.key, spec.proposal) == (stopped["key"], PROPOSAL)
    assert spec.resumed_session == SavedSession.model_validate(saved)
    async with app.state.sessions() as session:
        notification = await session.scalar(select(Notification).where(Notification.run_id == run_id))
        assert notification is not None
        assert notification.resolved_at is not None  # resumed: the draft no longer waits


async def test_continue_on_a_committed_session_starts_a_new_one_with_its_conversation_and_keys(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    committed = await new_task(client)
    run_id = committed["run"]["run_id"]
    await add_output(app, run_id, "proposal", PROPOSAL)
    await add_output(app, run_id, "tasks", {"created": {"export": f"gh:{TASK_REPO}#40"}, "edited": []})
    async with app.state.sessions() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        message = {"project_id": run.project_id, "task_key": run.task_key, "run_id": run_id, "source": "session"}
        at = datetime.now(UTC)
        session.add(
            TaskMessage(key="m1", author_type="agent", author="Plan", body="One task: export.", at=at, **message)
        )
        await session.commit()
    await finish(client, run_id, "succeeded")
    before = await task_row(app, committed["key"])

    followed = await plan(client, committed["key"])

    assert followed.status_code == HTTPStatus.CREATED, followed.text
    key = followed.json()["key"]
    assert key == f"fact:{PROJECT}/plan-2"
    assert await task_row(app, committed["key"]) == before == ("closed", "completed", MESSAGE)  # left as it was
    state, _, body = await task_row(app, key)
    assert state == "open"
    assert body is not None
    assert all(part in body for part in (committed["key"], f"gh:{TASK_REPO}#40", MESSAGE, "One task: export."))
    spec = temporal.started[-1][1]
    assert (spec.task.key, spec.proposal) == (key, None)  # a committed proposal is not carried over


async def test_a_closed_session_task_is_listed_only_by_the_closed_status(
    client: AsyncClient, github: FakeGitHub
) -> None:
    del github
    ended = await new_task(client)
    await finish(client, ended["run"]["run_id"], "stopped")
    assert (await discard(client, ended["key"])).status_code == HTTPStatus.OK
    tasks = f"/api/v1/projects/{PROJECT}/tasks"

    closed = (await client.get(tasks, params={"scope": "closed"})).json()
    by_status = (await client.get(tasks, params={"scope": "closed", "state": "closed"})).json()

    assert ended["key"] not in [t["key"] for t in closed]
    assert ended["key"] in [t["key"] for t in by_status]


@pytest.mark.parametrize(
    "error",
    [RPCError("down", RPCStatusCode.UNAVAILABLE, b""), RuntimeError("boom")],
    ids=["temporal-refuses", "unexpected"],
)
async def test_a_failed_start_leaves_nothing_new(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, github: FakeGitHub, error: Exception
) -> None:
    del github
    dropped = await new_task(client)
    await finish(client, dropped["run"]["run_id"], "stopped")
    assert (await discard(client, dropped["key"])).status_code == HTTPStatus.OK
    temporal.refuse = error

    failed_new = await client.post(f"/api/v1/projects/{PROJECT}/planning-sessions", json={"message": MESSAGE})
    failed_continue = await plan(client, dropped["key"])

    assert failed_new.status_code >= HTTPStatus.INTERNAL_SERVER_ERROR
    assert failed_continue.status_code >= HTTPStatus.INTERNAL_SERVER_ERROR
    async with app.state.sessions() as session:
        failed = await store.find(session, f"fact:{PROJECT}/plan-2")  # its failed start's run is kept, so is the row
        assert failed is not None
        assert (failed.state, failed.close_reason) == ("closed", "dropped")
        row = await store.find(session, dropped["key"])
        assert row is not None
        assert (row.state, row.close_reason) == ("closed", "dropped")  # closed again with its old reason
    temporal.refuse = None
    assert (await new_task(client))["key"] == f"fact:{PROJECT}/plan-3"  # plan-2's failed run keeps its number
