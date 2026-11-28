"""Hydrate: `POST /tasks/{key}/hydrate` re-reads a task into the mirror; `report_status` calls it after its writes."""

from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx
import pytest
from fact.api.mirror.compute import load
from fact.core.activity_contract import ReportStatusInput
from fact.core.github import app as github_app
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.worker.activities.task_status import TaskStatusActivities
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from issues_env import PROJECT, write_issues_config
from mirror_github import FakeApp, MirrorGitHub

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
    async with AsyncClient(transport=ASGITransport(app=app)) as http:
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


async def test_a_label_report_status_adds_is_in_the_mirror_when_it_returns(
    app: FastAPI, api: httpx.AsyncClient, settings: Settings
) -> None:
    spec = ReportStatusInput(run_id="r1", project=PROJECT, task_key=TASK, event="gate_opened", detail="a question")

    await TaskStatusActivities(settings, api).report_status(spec)

    async with app.state.sessions() as session:
        row = (await load(session))[TASK.lower()]
    assert NEEDS_HUMAN in row.labels
