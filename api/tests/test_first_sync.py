"""A project's first sync: its first pass compares its open tasks; kept, and waiting longer, on failure."""

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fact.api.sync.budget import Deadline
from fact.api.sync.run import SyncReport, sync_pass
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


async def _pass(app: FastAPI, github: MirrorGitHub, box: float = 60) -> SyncReport:
    state = app.state
    return await sync_pass(state.settings, state.sessions, FakeApp(github), Deadline(box), project=PROJECT)  # type: ignore[arg-type]


async def test_a_first_sync_reads_the_issues_with_their_relations(app: FastAPI, github: MirrorGitHub) -> None:
    github.add(1, READY)
    github.add(2, READY, blocked_by=[1])
    github.add(3, "bug")  # no fact label: not mirrored
    github.add(4, READY, state="closed", reason="completed")  # closed before the project joined
    await _request(app)

    report = await _pass(app, github)

    assert (report.first_synced, report.finished) == (True, True)
    async with app.state.sessions() as session:
        rows = await load(session)
    assert set(rows) == {key(1), key(2)}
    assert rows[key(2)].waiting_on == [key(1)]
    assert (await _project(app)).first_sync_requested_at is None


async def test_an_issue_changed_during_its_first_sync_is_read_again(app: FastAPI, github: MirrorGitHub) -> None:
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

    assert (await _pass(app, github)).first_synced

    async with app.state.sessions() as session:
        assert (await load(session))[key(1)].state == "closed"


async def test_a_first_sync_its_time_box_cut_stays_asked_for_and_does_not_count_as_a_failure(
    app: FastAPI, github: MirrorGitHub
) -> None:
    for n in (1, 2, 3):
        github.add(n, READY, updated=n)
    github.page_size = 1
    await _request(app)

    report = await _pass(app, github, box=0)

    assert (report.first_synced, report.finished, report.retry_at) == (False, False, None)
    project = await _project(app)
    assert project.first_sync_requested_at is not None
    assert project.first_sync_failures == 0
    assert (await _pass(app, github)).first_synced


def _fail_second_page(github: MirrorGitHub) -> None:
    real = github.handle

    def handle(request: httpx.Request) -> httpx.Response:
        if b"states: OPEN" in request.content and json.loads(request.content)["variables"]["after"]:
            return httpx.Response(502, json={"message": "Bad gateway"})
        return real(request)

    github.handle = handle  # type: ignore[method-assign]


@pytest.mark.parametrize("cause", ["failure", "rate floor"])
async def test_a_first_sync_that_fails_stays_requested_waits_longer_each_time_and_goes_on_from_its_page(
    app: FastAPI, github: MirrorGitHub, cause: str
) -> None:
    for n in (1, 2, 3):
        github.add(n, READY, updated=n)
    github.page_size = 1
    if cause == "failure":
        _fail_second_page(github)
    else:
        github.remaining = 10  # under the floor of 500, learned from the first answer
    await _request(app)
    first = app.state.settings.task_sync.first_sync_retry_seconds

    waits = []
    for _ in range(2):
        before = datetime.now(UTC)
        report = await _pass(app, github)
        assert (report.first_synced, report.finished) == (False, True)  # not cut: it waits for its retry
        assert report.retry_at is not None
        waits.append((report.retry_at - before).total_seconds())

    assert [first <= waits[0] < 2 * first, 2 * first <= waits[1] < 4 * first] == [True, True]
    project = await _project(app)
    assert project.first_sync_requested_at is not None
    async with app.state.sessions() as session:
        cursor = await session.get(TaskCursor, REPO)
        assert cursor is not None
        assert cursor.compare_after == "1"  # what it read is kept: the next attempt goes on from there
        cursor.budgets = {}  # (the rate budget's reset came)
        await session.commit()

    github.handle = MirrorGitHub.handle.__get__(github)  # type: ignore[method-assign]
    github.remaining = 4000
    github.compared.clear()

    assert (await _pass(app, github)).first_synced
    async with app.state.sessions() as session:
        assert set(await load(session)) == {key(1), key(2), key(3)}
    assert (await _project(app)).first_sync_failures == 0
    assert github.compared == [2, 3]
