"""A project's first sync: its open tasks compared beside a full pass, then its pool filled; kept on failure."""

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fact.api.sync import first_sync_run
from fact.api.sync.budget import Deadline
from fact.api.sync.first_sync_run import run_next
from fact.api.sync.lease import FIRST_SYNC, FULL_PASS, Lease
from fact.api.sync.run import sync_pass
from fact.api.sync.service import Service, full_pass_claim
from fact.core.models import Project
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.task_mirror_models import TaskCursor
from fastapi import FastAPI
from issues_env import PROJECT, write_issues_config
from mirror_github import START, FakeApp, MirrorGitHub
from mirror_rows import load
from sqlalchemy import select, update

READY = "fact:ready"
REPO = "acme/app"


def key(n: int) -> str:
    return f"gh:{REPO}#{n}"


@pytest.fixture
def github() -> MirrorGitHub:
    return MirrorGitHub()


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record the projects whose pool a first sync filled."""
    filled: list[str] = []

    async def start_ready(_state: Any, project: str) -> list:  # noqa: ANN401
        filled.append(project)
        return []

    monkeypatch.setattr(first_sync_run, "start_ready", start_ready)
    return filled


async def _request(app: FastAPI, **values: Any) -> None:  # noqa: ANN401
    async with app.state.sessions() as session:
        when = datetime.now(UTC) - timedelta(minutes=1)
        await session.execute(
            update(Project).where(Project.name == PROJECT).values(first_sync_requested_at=when, **values)
        )
        await session.commit()


async def _project(app: FastAPI) -> Project:
    async with app.state.sessions() as session:
        return (await session.scalars(select(Project).where(Project.name == PROJECT))).one()


async def _first_sync(app: FastAPI, github: MirrorGitHub) -> str | None:
    lease = Lease(app.state.sessions, FIRST_SYNC, "first-sync")
    return await run_next(app.state, FakeApp(github), lease, 60, lambda: False)  # type: ignore[arg-type]


async def test_a_first_sync_reads_the_issues_with_their_relations_and_fills_the_pool_beside_a_full_pass(
    app: FastAPI, github: MirrorGitHub, started: list[str]
) -> None:
    github.add(1, READY)
    github.add(2, READY, blocked_by=[1])
    github.add(3, "bug")  # no fact label: not mirrored
    github.add(4, READY, state="closed", reason="completed")  # closed before the project joined
    await _request(app)
    assert await Lease(app.state.sessions, FULL_PASS, "a full pass").acquire("other/repo")  # one is running

    assert await _first_sync(app, github) == PROJECT

    async with app.state.sessions() as session:
        rows = await load(session)
    assert set(rows) == {key(1), key(2)}
    assert rows[key(2)].waiting_on == [key(1)]
    assert (await _project(app)).first_sync_requested_at is None
    assert started == [PROJECT]


async def test_an_issue_changed_during_its_first_sync_is_read_again(
    app: FastAPI, github: MirrorGitHub, started: list[str]
) -> None:
    github.page_size = 1
    github.add(1, READY)
    github.add(2, READY)
    real = github._open_page  # noqa: SLF001

    def page(labels: list[str], after: str | None) -> dict[str, Any]:
        found = real(labels, after)
        if after is not None:  # the first issue, read with the first page, closes while the second is read
            github.issues[1].state = "closed"
            github.issues[1].updated = int((datetime.now(UTC) - START).total_seconds() // 60) + 1
        return found

    github._open_page = page  # type: ignore[method-assign]  # noqa: SLF001
    await _request(app)

    assert await _first_sync(app, github) == PROJECT

    async with app.state.sessions() as session:
        assert (await load(session))[key(1)].state == "closed"
    assert started == [PROJECT]


def _fail_second_page(github: MirrorGitHub) -> None:
    real = github.handle

    def handle(request: httpx.Request) -> httpx.Response:
        if b"states: OPEN" in request.content and json.loads(request.content)["variables"]["after"]:
            return httpx.Response(502, json={"message": "Bad gateway"})
        return real(request)

    github.handle = handle  # type: ignore[method-assign]


@pytest.mark.parametrize("cause", ["failure", "rate floor"])
async def test_a_first_sync_that_fails_stays_requested_waits_and_goes_on_from_its_page(
    app: FastAPI, github: MirrorGitHub, started: list[str], cause: str
) -> None:
    for n in (1, 2, 3):
        github.add(n, READY, updated=n)
    github.page_size = 1
    if cause == "failure":
        _fail_second_page(github)
    else:
        github.remaining = 10  # under the floor of 500, learned from the first answer
    await _request(app)

    assert await _first_sync(app, github) is None

    project = await _project(app)
    assert project.first_sync_requested_at is not None
    assert project.first_sync_failures == 1
    assert project.first_sync_retry_at is not None
    assert project.first_sync_retry_at > datetime.now(UTC)
    async with app.state.sessions() as session:
        cursor = await session.get(TaskCursor, REPO)
        assert cursor is not None
        assert cursor.compare_after == "1"  # what it read is kept: the next attempt goes on from there
        cursor.budgets = {}  # (the rate budget's reset came)
        await session.commit()
    github.requests.clear()
    assert await _first_sync(app, github) is None  # not before its retry time
    assert github.requests == []

    github.handle = MirrorGitHub.handle.__get__(github)  # type: ignore[method-assign]
    github.remaining = 4000
    github.compared.clear()
    await _request(app, first_sync_retry_at=datetime.now(UTC) - timedelta(seconds=1))

    assert await _first_sync(app, github) == PROJECT
    async with app.state.sessions() as session:
        assert set(await load(session)) == {key(1), key(2), key(3)}
    assert github.compared == [2, 3]
    assert started == [PROJECT]


async def test_a_full_pass_skips_a_project_whose_first_sync_runs(app: FastAPI, github: MirrorGitHub) -> None:
    github.add(1, READY)
    await _request(app)
    svc = Service(app.state, FakeApp(github), 3600, 60)  # type: ignore[arg-type]
    lease = svc.lease(FULL_PASS)
    assert await lease.acquire()
    first = Lease(app.state.sessions, FIRST_SYNC, "first-sync")
    assert await first.acquire(REPO.lower())

    async def full() -> list[str]:
        claim = full_pass_claim(svc, lease)
        report = await sync_pass(app.state.settings, app.state.sessions, svc.app, Deadline(60), claim=claim)
        return [c.repo for c in report.changes] + [c.repo for c in report.compared]

    assert await full() == []
    await first.release()

    assert await full() == [REPO, REPO]
