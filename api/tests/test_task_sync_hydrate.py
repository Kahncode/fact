"""The hydrate phase and the config reads it relies on, against a fake GitHub: what it removes, keeps and never touches."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fact.api.sync.budget import Deadline
from fact.api.sync.run import SyncReport
from fact.core.models import Project, Run
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.settings_sections import TaskSyncSettings
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from issues_env import PROJECT, write_issues_config
from mirror_github import FakeApp, MirrorGitHub
from mirror_github_home import HomeGitHub
from mirror_rows import load
from pass_env import sync_pass
from sqlalchemy import select, update

READY, NEEDS_HUMAN = "fact:ready", "fact:needs-human"
MISSED, GRAPHQL_READS = 2, 2  # the issue a batch misses; then that batch and the single read after it


def key(n: int) -> str:
    return f"gh:acme/app#{n}"


@pytest.fixture
def github() -> MirrorGitHub:
    return MirrorGitHub()


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    reset_settings()
    yield Settings()
    reset_settings()


async def _sync(app: FastAPI, github: MirrorGitHub, *, max_age: float = 600) -> SyncReport:
    """One pass without the crawl; `max_age` 0 makes the hydrate phase re-read every row not closed."""
    sync = TaskSyncSettings(hydrate_max_age_seconds=max_age, crawl_pages_per_pass=0)
    settings = app.state.settings.model_copy(update={"task_sync": sync})
    return await sync_pass(settings, app.state.sessions, FakeApp(github), Deadline(60))  # type: ignore[arg-type]


async def _rows(app: FastAPI) -> dict[str, MirroredTask]:
    async with app.state.sessions() as session:
        return await load(session)


async def test_an_issue_the_batch_did_not_return_is_read_again_before_its_row_goes(
    app: FastAPI, github: MirrorGitHub
) -> None:
    github.add(1, READY)
    github.add(2, READY)
    await _sync(app, github)
    real, batch_missed = github.node, False

    def node(n: int) -> dict | None:
        nonlocal batch_missed
        if n == MISSED and not batch_missed:  # the batch's read of #2 misses, as a flaky answer would
            batch_missed = True
            return None
        return real(n)

    github.node = node  # type: ignore[method-assign]
    graphql_before = len([r for r in github.requests if r[1] == "/graphql"])

    report = await _sync(app, github, max_age=0)

    assert set(await _rows(app)) == {key(1), key(2)}  # the second, single read found it
    assert report.hydrated is not None
    assert report.hydrated.gone == []
    assert len([r for r in github.requests if r[1] == "/graphql"]) - graphql_before == GRAPHQL_READS


async def test_a_closed_row_is_read_again_at_its_own_age_or_once_its_issue_changed(
    app: FastAPI, github: MirrorGitHub
) -> None:
    last_read = {1: ("open", 1), 2: ("closed", 1), 3: ("closed", 25), 4: ("closed", 1)}  # hours ago
    for n, (state, _) in last_read.items():
        github.add(n, READY, state=state)
    await _sync(app, github)
    now = datetime.now(UTC)
    async with app.state.sessions() as session:
        for n, (_, hours) in last_read.items():
            when = now - timedelta(hours=hours)
            await session.execute(
                update(MirroredTask).where(MirroredTask.key == key(n)).values(relations_synced_at=when)
            )
        await session.commit()
        before = {k: row.relations_synced_at for k, row in (await load(session)).items()}
    github.issues[4].updated = 100  # changed since

    await _sync(app, github)

    after = {k: row.relations_synced_at for k, row in (await _rows(app)).items()}
    assert None not in after.values()
    assert {k for k in after if after[k] != before[k]} == {key(1), key(3), key(4)}


async def test_a_repository_the_token_cannot_see_does_not_read_as_its_issues_gone(
    app: FastAPI, github: MirrorGitHub
) -> None:
    github.add(1, READY)
    await _sync(app, github)
    github.node = lambda _: None  # type: ignore[method-assign]  # the batch answers null for every node
    handle = github.handle

    def handle_without_repository(request: httpx.Request) -> httpx.Response:
        response = handle(request)
        if request.url.path == "/graphql" and b"repository(" in request.content:
            return httpx.Response(200, json={"data": {"repository": None}})  # the single read: no such repository
        return response

    github.handle = handle_without_repository  # type: ignore[method-assign]

    report = await _sync(app, github, max_age=0)

    assert key(1) in await _rows(app)
    assert report.hydrated is not None
    assert (report.hydrated.gone, report.hydrated.skipped) == ([], {"acme/app"})


async def test_a_task_gone_at_github_stays_closed_while_a_run_references_it(app: FastAPI, github: MirrorGitHub) -> None:
    github.add(1, READY)
    await _sync(app, github)
    async with app.state.sessions() as session:
        row = (await load(session))[key(1)]
        project_id = await session.scalar(select(Project.id).where(Project.name == PROJECT))
        session.add(
            Run(workflow_id="wf-1", project_id=project_id, task_key=key(1), workflow_type="std", task_id=row.id)
        )
        await session.commit()
    del github.issues[1]

    await _sync(app, github, max_age=0)

    row = (await _rows(app))[key(1)]
    assert (row.state, row.close_reason) == ("closed", "deleted")
    async with app.state.sessions() as session:
        run = await session.scalar(select(Run).where(Run.task_key == key(1)))
    assert run is not None
    assert run.task_id == row.id


async def test_a_project_whose_config_cannot_be_read_keeps_its_rows(app: FastAPI, github: MirrorGitHub) -> None:
    github.add(1, READY)
    await _sync(app, github)
    async with app.state.sessions() as session:
        await session.execute(update(Project).where(Project.name == PROJECT).values(path=None))
        await session.commit()
    home = HomeGitHub()
    home.issues = github.issues
    home.config_status = 503  # the home's `.fact/project.yaml` cannot be read this pass

    report = await _sync(app, home, max_age=0)

    row = (await _rows(app))[key(1)]
    assert (row.minimal, row.project) == (False, PROJECT)
    assert report.hydrated is not None
    assert report.hydrated.gone == []


async def test_nothing_is_held_for_an_unsynced_repository_while_a_config_cannot_be_read(
    app: FastAPI, github: MirrorGitHub
) -> None:
    github.add(1, READY, body="Depends on other/lib#3\n")
    home = HomeGitHub()
    home.issues = github.issues
    home.config_status = 503
    async with app.state.sessions() as session:
        await session.execute(update(Project).where(Project.name == PROJECT).values(path=None))
        await session.commit()

    report = await _sync(app, home)

    assert report.held == []
    assert NEEDS_HUMAN not in github.issues[1].labels
