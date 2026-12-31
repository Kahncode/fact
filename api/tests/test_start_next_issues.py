"""
`start_next` on issues against a fake GitHub.

Started by the foreman's pass, a stale candidate skipped, the preview from the mirror alone, and the failure cap held at the
run's end, or by the next pass when that failed, and released by the label.
"""

from collections.abc import Iterator
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api.scheduler import start_next
from fact.api.sync.budget import Deadline
from fact.core.github import app as github_app
from fact.core.models import Project
from fact.core.pools import DEFAULT_POOL
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from issues_env import PROJECT, write_issues_config
from mirror_github import FakeApp, MirrorGitHub
from mirror_github_home import HomeGitHub
from pass_env import pass_projects, sync_pass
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
    await sync_pass(app.state.settings, app.state.sessions, FakeApp(github), Deadline(60))


async def test_a_task_labelled_ready_starts_at_the_next_sync_pass(
    app: FastAPI, github: MirrorGitHub, temporal: FakeTemporal
) -> None:
    github.add(1, READY, "type:bug")
    report = await pass_projects(app.state, FakeApp(github), Deadline(60))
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

    report = await pass_projects(app.state, FakeApp(home), Deadline(60))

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


async def _fail_to_the_cap(client: AsyncClient, number: int) -> None:
    await client.post("/api/v1/scheduler/off")  # the runs are history only: nothing restarts the task
    for n in range(1, 4):
        body = {
            "workflow_id": f"run-{n}",
            "project": PROJECT,
            "task_key": f"gh:acme/app#{number}",
            "workflow_type": "x",
        }
        run = (await client.post("/api/v1/run-records", json={**body, "trigger": "scheduler"})).json()
        await client.patch(f"/api/v1/runs/{run['id']}", json=FAILED)


@pytest.mark.usefixtures("temporal")
async def test_a_hold_the_run_end_could_not_write_is_written_once_by_the_next_passes(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub, tmp_path: Path
) -> None:
    github.add(12, READY)
    await _sync(app, github)
    config = tmp_path / "home" / ".fact" / "project.yaml"
    valid = config.read_text(encoding="utf-8")
    config.write_text(f"{valid}unknown: 1\n", encoding="utf-8")  # as an upgrade that refuses one of its keys leaves it
    await _fail_to_the_cap(client, 12)
    assert NEEDS_HUMAN not in github.issues[12].labels

    config.write_text(valid, encoding="utf-8")
    for _ in range(2):
        await pass_projects(app.state, FakeApp(github), Deadline(60))

    assert NEEDS_HUMAN in github.issues[12].labels
    assert len(github.comments) == 1
    needs = (await client.get(f"/api/v1/projects/{PROJECT}/tasks/gh:acme/app%2312")).json()["needs"]
    assert (needs["notification_type"], needs["human_need"]) == ("task_held", "instruction")  # Reschedule's card


async def test_a_run_end_at_the_failure_cap_holds_the_issue_and_removing_the_label_releases_it(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub, temporal: FakeTemporal
) -> None:
    github.add(12, READY)
    await _sync(app, github)
    await _fail_to_the_cap(client, 12)

    assert NEEDS_HUMAN in github.issues[12].labels
    assert len(github.comments) == 1
    held = [
        n for n in (await client.get("/api/v1/notifications")).json()["items"] if n["notification_type"] == "task_held"
    ]
    assert [(n["title"], n["held_reason"]) for n in held] == [
        ("Issue 12 is held: the last 3 runs failed in a row", "the last 3 runs failed in a row")
    ]
    await client.post("/api/v1/scheduler/on")
    assert temporal.started == []

    github.issues[12].labels.remove(NEEDS_HUMAN)  # a person releases it
    response = await client.post("/api/v1/tasks/gh:acme/app%2312/hydrate")

    assert response.status_code == HTTPStatus.OK, response.text
    assert temporal.started == ["run-gh-acme-app-12-1"]  # the hydrate changed the task: it starts at once
    assert len(github.comments) == 1  # held once per streak
