"""
`start_next` routes each task with its project's `route` hook: a raise holds the task, once per error, with no run.

An answer too late holds nothing (`test_start_next_late_route.py`). A new config version made current releases the hold; a scheduled task never routes.
"""

from collections.abc import Iterator
from http import HTTPStatus
from pathlib import Path

import httpx
import pytest
from fact.api.scheduler import start_next
from fact.api.sync.budget import Deadline
from fact.core.github import app as github_app
from fact.core.hooks import TaskInfo
from fact.core.models import Run
from fact.core.pools import DEFAULT_POOL
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from httpx import AsyncClient
from issues_env import PROJECT, write_issues_config
from mirror_github import FakeApp, MirrorGitHub
from mirror_rows import changed_since
from pass_env import sync_pass
from routing_env import BUILD_ID, route_raises
from runner_github_env import runner_headers
from scheduler_env import FakeTemporal, connect_runner
from sqlalchemy import select

READY, NEEDS_HUMAN = "fact:ready", "fact:needs-human"
POOL = f"{PROJECT}/{DEFAULT_POOL}"
ERROR = "route raised ValueError: nowhere to go (task gh:acme/app#1)"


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
async def temporal(app: FastAPI, github: MirrorGitHub) -> FakeTemporal:
    """Acme's issues #1 (first in order) and #2, synced; `route` raises on #1 alone."""
    github.add(1, READY, "priority:high")
    github.add(2, READY)
    await _sync(app, github)
    fake = FakeTemporal()
    fake.route = _raise_on_first
    app.state.temporal = fake
    await connect_runner(app.state, POOL)
    return fake


def _raise_on_first(task: TaskInfo) -> str | BaseException:
    return route_raises(ERROR) if task.key == "gh:acme/app#1" else "standard"


async def _sync(app: FastAPI, github: MirrorGitHub) -> None:
    await sync_pass(app.state.settings, app.state.sessions, FakeApp(github), Deadline(60))


async def _held(client: AsyncClient) -> list[tuple[str, str, bool]]:
    items = (await client.get("/api/v1/notifications", params={"resolved": "all"})).json()["items"]
    return [(n["title"], n["body"], n["resolved_at"] is None) for n in items if n["notification_type"] == "task_held"]


async def test_a_scheduled_start_whose_route_raises_holds_the_task_once_and_starts_the_next(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub, temporal: FakeTemporal
) -> None:
    result = await start_next(app.state, PROJECT)

    assert temporal.started == ["run-gh-acme-app-2-1"]  # the next candidate
    assert temporal.pins == {"run-gh-acme-app-2-1": BUILD_ID}
    assert [(s.task_key, s.reason) for s in result.skipped] == [
        ("gh:acme/app#1", f"gh:acme/app#1 is held: routing failed: {ERROR}")
    ]
    async with app.state.sessions() as session:
        assert list(await session.scalars(select(Run.task_key))) == ["gh:acme/app#2"]  # no run row for #1
    assert NEEDS_HUMAN in github.issues[1].labels
    assert [n for n, _ in github.comments] == [1]
    assert ERROR in github.comments[0][1]
    assert await _held(client) == [("Issue 1 is held: routing failed", ERROR, True)]

    github.issues[1].labels.remove(NEEDS_HUMAN)  # a person releases it, the error still there
    await changed_since(app)
    await _sync(app, github)
    again = await start_next(app.state, PROJECT)

    assert [s.task_key for s in again.skipped] == ["gh:acme/app#1"]  # refused again, with no run
    assert len(github.comments) == 1  # once per error: no second comment
    assert [title for title, _, _ in await _held(client)] == ["Issue 1 is held: routing failed"]  # nor notification


async def test_a_scheduled_start_nothing_runs_the_project_for_holds_no_task_and_starts_it_later(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub, temporal: FakeTemporal
) -> None:
    temporal.route, temporal.taken = lambda _task: TimeoutError(), False  # connected, but no worker takes the call

    result = await start_next(app.state, PROJECT)

    assert "no runner is ready for the issues project" in result.skipped[0].reason
    assert NEEDS_HUMAN not in github.issues[1].labels
    assert (github.comments, await _held(client), temporal.started) == ([], [], [])

    temporal.route = lambda _task: "standard"  # its runner runs it now
    await start_next(app.state, PROJECT)

    assert temporal.started == ["run-gh-acme-app-1-1"]


async def test_a_new_config_version_made_current_releases_the_routing_hold(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub, temporal: FakeTemporal
) -> None:
    await start_next(app.state, PROJECT)  # holds #1, starts #2
    release = "/api/v1/runner/projects/issues/route-holds/release"

    runner = await runner_headers(app, POOL)
    same = await client.post(
        release, json={"build_id": BUILD_ID}, headers=runner
    )  # the version that failed, made current again
    temporal.route = lambda _task: "standard"  # the fixed version routes it, which the project's runner makes current
    fixed = await client.post(release, json={"build_id": "a" * 12 + "+fixed"}, headers=runner)

    assert (same.status_code, fixed.status_code) == (HTTPStatus.OK, HTTPStatus.OK), fixed.text
    assert (same.json(), fixed.json()) == ({"released": []}, {"released": ["gh:acme/app#1"]})
    assert NEEDS_HUMAN not in github.issues[1].labels
    assert await _held(client) == [("Issue 1 is held: routing failed", ERROR, False)]  # resolved
    async with app.state.sessions() as session:
        row = await session.scalar(select(MirroredTask).where(MirroredTask.key == "gh:acme/app#1"))
        assert row is not None
        assert (row.route_held_for, NEEDS_HUMAN in row.labels) == (None, False)
    assert "run-gh-acme-app-1-1" in temporal.started  # offered to the scheduler at once


async def test_a_release_github_refuses_for_one_task_still_releases_the_others(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub, temporal: FakeTemporal, monkeypatch: pytest.MonkeyPatch
) -> None:
    temporal.route = lambda _task: route_raises(ERROR)
    await start_next(app.state, PROJECT)  # holds both
    temporal.route = lambda _task: "standard"
    handle = github.handle

    def _refusing_the_first(request: httpx.Request) -> httpx.Response:
        if request.method != "GET" and "/issues/1/labels" in request.url.path:
            return httpx.Response(HTTPStatus.INTERNAL_SERVER_ERROR)
        return handle(request)

    monkeypatch.setattr(github, "handle", _refusing_the_first)

    released = await client.post(
        "/api/v1/runner/projects/issues/route-holds/release",
        json={"build_id": "a" * 12 + "+fixed"},
        headers=await runner_headers(app, POOL),
    )

    assert released.status_code == HTTPStatus.OK, released.text
    assert released.json() == {"released": ["gh:acme/app#2"]}
    assert NEEDS_HUMAN in github.issues[1].labels
    assert "run-gh-acme-app-2-1" in temporal.started  # offered to the scheduler at once
