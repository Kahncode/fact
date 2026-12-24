"""
`start_next` on issues against a fake GitHub.

Started by the sync pass, a stale candidate skipped, the preview from the mirror alone, and the failure cap held at the
run's end and released by the label.
"""

from collections.abc import Iterator
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api.scheduler import start_next
from fact.api.sync.budget import Deadline
from fact.api.sync.full_pass import sync_and_start
from fact.api.sync.run import sync_pass
from fact.core.github import app as github_app
from fact.core.models import Project
from fact.core.pools import DEFAULT_POOL
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from issues_env import PROJECT, write_issues_config
from mirror_github import FakeApp, MirrorGitHub
from mirror_github_home import HomeGitHub
from scheduler_env import FakeTemporal, connect_runner
from sqlalchemy import update

READY, NEEDS_HUMAN = "fact:ready", "fact:needs-human"
FAILED = {"status": "finished", "outcome": "failed", "ended_at": "2026-11-28T00:00:00Z"}


@pytest.fixture
def github() -> MirrorGitHub:
    return MirrorGitHub()


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, github: MirrorGitHub) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: FakeApp(github))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def temporal(app: FastAPI) -> FakeTemporal:
    app.state.temporal = FakeTemporal()
    await connect_runner(app.state, f"{PROJECT}/{DEFAULT_POOL}")
    return app.state.temporal


async def _sync(app: FastAPI, github: MirrorGitHub) -> None:
    await sync_pass(app.state.settings, app.state.sessions, FakeApp(github), Deadline(60))  # type: ignore[arg-type]


async def test_a_task_labelled_ready_starts_at_the_next_sync_pass(
    app: FastAPI, github: MirrorGitHub, temporal: FakeTemporal
) -> None:
    github.add(1, READY, "type:bug")
    report = await sync_and_start(app.state, FakeApp(github), Deadline(60))  # type: ignore[arg-type]
    assert report.started == temporal.started == ["run-gh-acme-app-1-1"]


async def test_a_project_registered_without_a_checkout_starts_its_ready_task(
    app: FastAPI, temporal: FakeTemporal, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = HomeGitHub()
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: FakeApp(home))
    home.add(1, READY, "type:bug")
    async with app.state.sessions() as session:
        await session.execute(update(Project).where(Project.name == PROJECT).values(path=None))
        await session.commit()

    report = await sync_and_start(app.state, FakeApp(home), Deadline(60))  # type: ignore[arg-type]

    assert report.started == temporal.started == ["run-gh-acme-app-1-1"]


async def test_a_candidate_closed_since_the_mirror_read_it_is_skipped_and_the_next_starts(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub, temporal: FakeTemporal
) -> None:
    github.add(1, READY, "priority:high")
    github.add(2, READY)
    await _sync(app, github)
    github.issues[1].state, github.issues[1].reason = "closed", "not_planned"

    result = await start_next(app.state, PROJECT)  # its own pool: it declares none

    assert [s.task_key for s in result.skipped] == ["gh:acme/app#1"]
    assert temporal.started == ["run-gh-acme-app-2-1"]
    preview = [p["task"]["task_key"] for p in (await client.get("/api/v1/scheduler/preview")).json()["tasks"]]
    assert "gh:acme/app#1" not in preview  # the re-read wrote the close to the mirror


async def test_status_answers_from_the_mirror_without_calling_github(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub
) -> None:
    github.add(1, READY)
    github.add(2, READY, NEEDS_HUMAN)
    await _sync(app, github)
    await connect_runner(app.state, f"{PROJECT}/{DEFAULT_POOL}")
    github.requests.clear()

    state = (await client.get("/api/v1/scheduler")).json()
    preview = (await client.get("/api/v1/scheduler/preview")).json()

    assert github.requests == []
    assert state == {"switch": True, "on": True}
    assert [(p["task"]["task_key"], p["hold"]) for p in preview["tasks"]] == [
        ("gh:acme/app#1", None),
        ("gh:acme/app#2", "needs_human"),
    ]


async def test_a_run_end_at_the_failure_cap_holds_the_issue_and_removing_the_label_releases_it(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub, temporal: FakeTemporal
) -> None:
    github.add(12, READY)
    await _sync(app, github)
    await client.post("/api/v1/scheduler/off")  # the runs below are history only: nothing restarts the task
    for n in range(1, 4):
        body = {"workflow_id": f"run-{n}", "project": PROJECT, "task_key": "gh:acme/app#12", "workflow_type": "x"}
        run = (await client.post("/api/v1/run-records", json={**body, "trigger": "scheduler"})).json()
        await client.patch(f"/api/v1/runs/{run['id']}", json=FAILED)

    assert NEEDS_HUMAN in github.issues[12].labels
    assert len(github.comments) == 1
    held = [
        n for n in (await client.get("/api/v1/notifications")).json()["items"] if n["notification_type"] == "task_held"
    ]
    assert [n["title"] for n in held] == ["gh:acme/app#12 is held: the last 3 runs failed in a row"]
    await client.post("/api/v1/scheduler/on")
    assert temporal.started == []

    github.issues[12].labels.remove(NEEDS_HUMAN)  # a person releases it
    response = await client.post("/api/v1/tasks/gh:acme/app%2312/hydrate")

    assert response.status_code == HTTPStatus.OK, response.text
    assert temporal.started == ["run-gh-acme-app-12-1"]  # the hydrate changed the task: it starts at once
    assert len(github.comments) == 1  # held once per streak
