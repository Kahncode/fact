"""
Hydrate re-reads a task into the mirror.

`POST /tasks/{key}/hydrate` as `report_status` calls it after its writes, and the UI's Sync from GitHub through
`POST /projects/{project}/tasks/{key}/sync`.
"""

from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from db_conflicts import DEADLOCK, operational
from fact.api.mirror.store import find
from fact.api.mirror_writes import refresh
from fact.core.activity_inputs import ReportStatusInput
from fact.core.github import app as github_app
from fact.core.local_auth import auth_headers
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.worker.activities.task_status import TaskStatusActivities
from fact.worker.registry import StaticRegistry
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from issues_env import PROJECT, write_issues_config
from mirror_github import FakeApp, MirrorGitHub
from mirror_rows import load
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

READY, NEEDS_HUMAN = "fact:ready", "fact:needs-human"
TASK = "gh:acme/app#1"
HYDRATE = "/api/v1/tasks/gh:acme/app%231/hydrate"


@pytest.fixture
def github() -> MirrorGitHub:
    github = MirrorGitHub()
    github.add(1, READY, "priority:high", body="Depends on #2\n")
    github.add(2, state="closed", reason="completed")
    return github


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, github: MirrorGitHub) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: FakeApp(github))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def api(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """Reach the API as the worker does: a plain HTTP client, at `settings.api_url`."""
    async with AsyncClient(transport=ASGITransport(app=app), headers=auth_headers(app.state.settings)) as http:
        yield http


async def test_hydrate_mirrors_the_task_and_drops_it_once_deleted(client: AsyncClient, github: MirrorGitHub) -> None:
    task = (await client.post(HYDRATE)).json()["task"]
    assert (task["project"], task["priority"], task["depends_on"]) == (PROJECT, "high", ["gh:acme/app#2"])
    # one query reads the task and its relations, not what its `Depends on` names: #2 waits for the sync to read it
    assert task["waiting_on"] == ["gh:acme/app#2"]
    assert [s for m, p, s in github.requests if p == "/graphql"] == [200]  # one query

    del github.issues[1]
    assert (await client.post(HYDRATE)).json() == {"key": TASK, "task": None}
    assert (await client.post("/api/v1/tasks/task:M1-01/hydrate")).status_code == 422  # noqa: PLR2004


async def test_sync_from_the_ui_mirrors_the_issue_now(app: FastAPI, client: AsyncClient, github: MirrorGitHub) -> None:
    sync = f"/api/v1/projects/{PROJECT}/tasks/gh:acme/app%231/sync"
    github.issues[1].labels = [READY, "priority:urgent"]

    assert (await client.post(sync)).json() == {"key": TASK, "mirrored": True}

    async with app.state.sessions() as session:
        assert (await load(session))[TASK.lower()].priority == "urgent"
    assert (await client.post(f"/api/v1/projects/{PROJECT}/tasks/fact:{PROJECT}/nightly/sync")).status_code == 422  # noqa: PLR2004
    assert (await client.post("/api/v1/projects/nope/tasks/gh:acme/app%231/sync")).status_code == 404  # noqa: PLR2004


async def test_a_label_report_status_adds_is_in_the_mirror_when_it_returns(
    app: FastAPI, api: httpx.AsyncClient, settings: Settings, tmp_path: Path
) -> None:
    spec = ReportStatusInput(run_id="r1", project=PROJECT, task_key=TASK, event="gate_opened", detail="a question")

    # as a runner builds it: the project is the checkout of the version it serves, never read from the API
    checkouts = {PROJECT: tmp_path / "home"}  # `write_issues_config`'s
    await TaskStatusActivities(settings, api, StaticRegistry(), checkouts).report_status(spec)

    async with app.state.sessions() as session:
        row = (await load(session))[TASK.lower()]
    assert NEEDS_HUMAN in row.labels


@pytest.mark.parametrize(
    "conflict",
    [
        IntegrityError("INSERT INTO tasks", {}, Exception("UNIQUE constraint failed: tasks.key")),  # the same new row
        operational(DEADLOCK),  # the sync writing the same rows in the opposite order
    ],
)
async def test_hydrate_writes_again_after_a_conflict_with_the_sync(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch, conflict: Exception
) -> None:
    real, calls = refresh.hydrate, []

    async def conflicting(session: AsyncSession, *args: Any, **kw: Any) -> Any:  # noqa: ANN401
        row = await real(session, *args, **kw)
        calls.append(1)
        if len(calls) == 1:  # its writes are made: the flush meets the sync's
            raise conflict
        return row

    monkeypatch.setattr(refresh, "hydrate", conflicting)

    response = await client.post(HYDRATE)

    assert response.status_code == 200  # noqa: PLR2004
    assert response.json()["task"]["key"] == TASK
    assert len(calls) == 2  # noqa: PLR2004
    async with app.state.sessions() as session:
        assert TASK.lower() in await load(session)  # committed


async def test_removing_the_hold_on_the_task_resolves_its_task_held(client: AsyncClient, github: MirrorGitHub) -> None:
    github.issues[1].labels.append(NEEDS_HUMAN)
    await client.post(HYDRATE)
    body = {"workflow_id": "wf-1", "project": PROJECT, "task_key": TASK, "workflow_type": "standard"}
    run_id = (await client.post("/api/v1/run-records", json=body)).json()["id"]
    held = {"run_id": run_id, "notification_type": "task_held", "title": "held", "dedupe_key": f"{run_id}:held"}
    await client.post("/api/v1/notifications", json=held)

    github.issues[1].labels.remove(NEEDS_HUMAN)  # a person released it on GitHub
    await client.post(HYDRATE)

    assert (await client.get("/api/v1/notifications")).json()["items"] == []


async def test_a_task_held_outside_fact_gets_one_task_held_until_released(
    client: AsyncClient, github: MirrorGitHub
) -> None:
    github.issues[1].labels.append(NEEDS_HUMAN)  # the planner created it held, or a person added the label

    await client.post(HYDRATE)
    await client.post(HYDRATE)  # still held: no second one

    inbox = (await client.get("/api/v1/notifications")).json()["items"]
    assert [(n["notification_type"], n["run_id"], n["task_key"], n["body"]) for n in inbox] == [
        ("task_held", None, TASK, "Do what the task says, then choose Done.")
    ]
    github.issues[1].labels.remove(NEEDS_HUMAN)
    await client.post(HYDRATE)
    assert (await client.get("/api/v1/notifications")).json()["items"] == []


async def test_a_task_its_running_run_holds_waits_for_the_runs_own_task_held(
    client: AsyncClient, github: MirrorGitHub
) -> None:
    body = {"workflow_id": "wf-1", "project": PROJECT, "task_key": TASK, "workflow_type": "standard"}
    run_id = (await client.post("/api/v1/run-records", json=body)).json()["id"]
    github.issues[1].labels.append(NEEDS_HUMAN)  # the run's end reports the hold before it records the end

    await client.post(HYDRATE)
    assert (await client.get("/api/v1/notifications")).json()["items"] == []

    held = {"run_id": run_id, "notification_type": "task_held", "title": "held", "dedupe_key": f"{run_id}:held"}
    created = (await client.post("/api/v1/notifications", json=held)).json()
    assert created["task_key"] == TASK  # the run's task, stored on the notification


async def test_hydrate_writes_the_issues_current_body(app: FastAPI, client: AsyncClient, github: MirrorGitHub) -> None:
    await client.post(HYDRATE)
    github.issues[1].body = "Edited on GitHub."
    github.issues[1].updated += 1

    await client.post(HYDRATE)

    async with app.state.sessions() as session:
        assert (await find(session, TASK)).body == "Edited on GitHub."
