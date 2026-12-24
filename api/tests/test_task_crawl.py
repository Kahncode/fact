"""The crawl phase: a lap lists a task repository whole and reads what the mirror lacks, adding and never deleting."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from types import SimpleNamespace

import pytest
from fact.api.project_home import HomeError
from fact.api.sync import crawl
from fact.api.sync.budget import Deadline
from fact.api.sync.run import SyncReport
from fact.core.models import Project
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.settings_sections import TaskSyncSettings
from fact.core.task_mirror_models import MirroredTask, TaskCursor
from fastapi import FastAPI
from httpx import AsyncClient
from issues_env import PROJECT, write_issues_config
from mirror_github import FakeApp, MirrorGitHub
from mirror_rows import load
from pass_env import sync_pass
from sqlalchemy import delete, select, update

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


async def _pass(app: FastAPI, github: MirrorGitHub, *, interval: float = 86400, pages: int = 5) -> SyncReport:
    sync = TaskSyncSettings(crawl_interval_seconds=interval, crawl_pages_per_pass=pages)
    settings: Settings = app.state.settings.model_copy(update={"task_sync": sync})
    return await sync_pass(settings, app.state.sessions, FakeApp(github), Deadline(60))  # type: ignore[arg-type]


async def _rows(app: FastAPI) -> dict[str, MirroredTask]:
    async with app.state.sessions() as session:
        return await load(session)


async def _wipe_mirror(app: FastAPI) -> None:
    async with app.state.sessions() as session:
        await session.execute(delete(MirroredTask))
        await session.commit()


async def _cursor(app: FastAPI) -> TaskCursor:
    async with app.state.sessions() as session:
        found = await session.get(TaskCursor, REPO)
        assert found is not None
        return found


async def test_a_lap_brings_back_the_tasks_the_mirror_lost(app: FastAPI, github: MirrorGitHub) -> None:
    github.add(1, READY)
    github.add(2, READY, state="closed", reason="completed")
    github.add(3, "type:chore")  # no fact label: not a task
    github.add(4, READY, parent=1)
    await _pass(app, github)
    await _wipe_mirror(app)
    async with app.state.sessions() as session:
        cursor = await session.get(TaskCursor, REPO)
        assert cursor is not None
        cursor.since = datetime.now(UTC) + timedelta(days=1)  # the changes phase sees nothing new
        cursor.crawl_done_at = datetime.now(UTC) - timedelta(days=2)  # the last lap is over a day old
        await session.commit()

    report = await _pass(app, github)

    rows = await _rows(app)
    assert {k for k, r in rows.items() if not r.minimal} == {key(1), key(2), key(4)}
    assert rows[key(4)].parent == key(1)  # read with its relations, in the same batch
    assert report.crawled[0].added == 3  # noqa: PLR2004 - the three tasks above
    assert (await _cursor(app)).crawl_page is None


async def test_a_lap_is_not_due_until_the_interval_passed(app: FastAPI, github: MirrorGitHub) -> None:
    github.add(1, READY)
    await _pass(app, github)  # the repository's first lap
    await _wipe_mirror(app)
    async with app.state.sessions() as session:
        await session.execute(update(TaskCursor).values(since=datetime.now(UTC) + timedelta(days=1)))
        await session.commit()

    report = await _pass(app, github)

    assert report.crawled[0].pages == 0
    assert await _rows(app) == {}


async def test_a_lap_goes_on_over_passes_from_its_page(
    app: FastAPI, github: MirrorGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(crawl, "PER_PAGE", 2)
    github.page_size = 2
    for n in range(1, 6):
        github.add(n, READY)
    first = await _pass(app, github, pages=1)
    assert (first.crawled[0].pages, (await _cursor(app)).crawl_page) == (1, 2)
    await _wipe_mirror(app)
    async with app.state.sessions() as session:
        await session.execute(update(TaskCursor).values(since=datetime.now(UTC) + timedelta(days=1)))
        await session.commit()

    await _pass(app, github, pages=1)
    assert set(await _rows(app)) == {key(3), key(4)}  # page 2 of the lap
    await _pass(app, github, pages=1)

    assert set(await _rows(app)) == {key(3), key(4), key(5)}
    cursor = await _cursor(app)
    assert (cursor.crawl_page, cursor.crawl_done_at is not None) == (None, True)


async def test_a_lap_never_deletes_and_leaves_a_full_row_alone(app: FastAPI, github: MirrorGitHub) -> None:
    github.add(1, READY)
    github.add(2, READY)
    await _pass(app, github)
    del github.issues[2]  # gone at GitHub: the hydrate phase's to confirm, never the crawl's
    async with app.state.sessions() as session:
        await session.execute(update(TaskCursor).values(crawl_page=1))
        await session.commit()

    report = await _pass(app, github)

    assert key(2) in await _rows(app)
    assert report.crawled[0].added == 0


async def test_an_admin_starts_a_lap_now(app: FastAPI, client: AsyncClient, github: MirrorGitHub) -> None:
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert project is not None
    github.add(1, READY)
    await _pass(app, github)
    async with app.state.sessions() as session:
        cursor = await session.get(TaskCursor, REPO)
        assert cursor is not None
        cursor.crawl_done_at = datetime.now(UTC)
        await session.commit()

    response = await client.post(f"/api/v1/projects/{PROJECT}/task-crawl")

    assert response.status_code == 200, response.text  # noqa: PLR2004
    assert response.json() == {"repo": REPO}
    assert (await _cursor(app)).crawl_page == 1


@pytest.mark.parametrize(
    ("config", "code"),
    [
        (HomeError("cannot read .fact/project.yaml"), HTTPStatus.BAD_GATEWAY),
        (SimpleNamespace(task_source=None), HTTPStatus.UNPROCESSABLE_ENTITY),
    ],
    ids=["unreadable-config", "no-task-repository"],
)
async def test_a_lap_is_refused_when_the_project_has_no_task_repository_to_crawl(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch, config: object, code: HTTPStatus
) -> None:
    async def project_settings(*_args: object, **_kwargs: object) -> object:
        if isinstance(config, Exception):
            raise config
        return config

    monkeypatch.setattr("fact.api.routers.project_task_sync.project_settings", project_settings)

    response = await client.post(f"/api/v1/projects/{PROJECT}/task-crawl")

    assert response.status_code == code, response.text
    async with app.state.sessions() as session:
        assert await session.get(TaskCursor, REPO) is None  # nothing was marked


async def test_a_lap_of_an_unknown_project_is_not_found(client: AsyncClient) -> None:
    response = await client.post("/api/v1/projects/nobody/task-crawl")

    assert response.status_code == HTTPStatus.NOT_FOUND
