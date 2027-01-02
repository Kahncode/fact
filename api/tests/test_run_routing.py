"""`POST /api/v1/runs` routes a task with its project's `route` hook: the workflow it chose, pinned, or its error."""

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path

import pytest
from acme_github import CRITERIA, READY
from fact.api import capacity
from fact.api.app import create_app
from fact.core.hooks import TaskInfo
from fact.core.models import Notification, Run
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.types import StageSettings
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import MirrorGitHub
from project_homes import register_homes
from routing_env import BUILD_ID, route_raises
from run_start_env import Connection, FailingClient, start, write_config
from sqlalchemy import select
from task_repo import write

BUG = 8  # a ready bug of acme/app, beside the features of `acme_issues`
ERROR = "route raised ValueError: no route (task gh:acme/app#4)"


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, acme_home)))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def app(settings: Settings) -> AsyncIterator[FastAPI]:
    application = create_app(settings)
    async with application.router.lifespan_context(application):
        await register_homes(settings, application.state.sessions)
        application.state.temporal = Connection(None)
        yield application


def _bugs_to_bugfix(task: TaskInfo) -> str:
    """Route as a project might: a `type:bug` task to `bugfix`, any other to `standard`."""
    return "bugfix" if "type:bug" in task.labels else "standard"


async def test_a_start_runs_the_workflow_route_chose_pinned_to_the_version_that_answered(
    app: FastAPI, client: AsyncClient, acme_home: Path, acme_github: MirrorGitHub
) -> None:
    acme_github.add(BUG, READY, "type:bug", body="Fix it." + CRITERIA)
    write(acme_home, {".fact/workflows/bugfix.yaml": "stages:\n  implement: {prompt: fix_bug}\n"})
    fake = FailingClient()
    fake.route = _bugs_to_bugfix
    app.state.temporal = Connection(fake)

    bug = await start(client, task_key=f"gh:acme/app#{BUG}")
    feature = await start(client, task_key="gh:acme/app#4")

    assert (bug.status_code, feature.status_code) == (HTTPStatus.CREATED, HTTPStatus.CREATED), bug.text
    assert (bug.json()["workflow_type"], feature.json()["workflow_type"]) == ("bugfix", "standard")
    assert fake.types == ["bugfix", "standard"]
    assert fake.inputs[0].stages == {"implement": StageSettings(prompt="fix_bug")}  # its own file's stages
    assert fake.inputs[1].stages == {}
    assert fake.pins == [BUILD_ID, BUILD_ID]  # routing and running read the same `.fact/`
    routed = [(t.key, t.type, t.trigger, t.state) for t in fake.routed]
    assert routed == [(f"gh:acme/app#{BUG}", "bug", "manual", "ready"), ("gh:acme/app#4", "feature", "manual", "ready")]
    async with app.state.sessions() as session:
        assert set(await session.scalars(select(Run.workflow_type))) == {"bugfix", "standard"}


async def test_run_now_whose_route_raises_answers_the_error_and_holds_nothing(
    app: FastAPI, client: AsyncClient, acme_github: MirrorGitHub
) -> None:
    fake = FailingClient()
    fake.route = lambda _task: route_raises(ERROR)
    app.state.temporal = Connection(fake)

    response = await start(client, task_key="gh:acme/app#4")

    assert response.status_code == HTTPStatus.CONFLICT, response.text
    assert response.json()["detail"] == f"routing failed: {ERROR}"
    assert fake.ids == []  # no workflow started
    assert (await client.get("/api/v1/runs")).json() == []  # and no run row
    assert "fact:needs-human" not in acme_github.issues[4].labels
    async with app.state.sessions() as session:
        assert list(await session.scalars(select(Notification))) == []


async def test_a_route_too_slow_is_502_and_one_nothing_ran_says_what_its_runners_do(
    app: FastAPI, client: AsyncClient
) -> None:
    fake = FailingClient()
    fake.route = lambda _task: TimeoutError()
    app.state.temporal = Connection(fake)

    async def connect(hold: str | None = None) -> None:
        slots = capacity.PoolSlots(pool="acme/local", slots=1, free=1, hold=hold)
        async with app.state.sessions() as session:
            await capacity.record(session, "pc", [slots], datetime.now(UTC))

    slow = await start(client, task_key="gh:acme/app#4")
    fake.taken = False
    alone = await start(client, task_key="gh:acme/app#4")
    await connect()
    silent = await start(client, task_key="gh:acme/app#4")
    await connect(hold="still getting the acme project ready")
    loading = await start(client, task_key="gh:acme/app#4")

    assert slow.status_code == HTTPStatus.BAD_GATEWAY, slow.text
    assert "runner took longer than 10 s to answer the `route` hook" in slow.json()["detail"]
    assert {r.status_code for r in (alone, silent, loading)} == {HTTPStatus.CONFLICT}
    assert "no runner is connected to pool acme/local" in alone.json()["detail"]
    assert "Connected, but not running it: pc." in silent.json()["detail"]
    assert "Runner pc: still getting the acme project ready." in loading.json()["detail"]
    assert fake.ids == []
