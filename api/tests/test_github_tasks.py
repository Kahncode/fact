"""`gh:` task keys through the API: a project whose task source is GitHub Issues, against a fake GitHub."""

from collections.abc import Iterator
from dataclasses import replace
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest
from fact.api.routers import run_start as run_start_router
from fact.api.run_start import run_input
from fact.api.run_start_search import find_task
from fact.core.github import GitHubAppConfigError
from fact.core.github import app as github_app
from fact.core.pools import RunnerPoolSettings, keyed
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI, HTTPException
from httpx import AsyncClient
from issues_env import PROJECT, FakeApp, FakeIssues, write_issues_config
from scheduler_env import FakeTemporal

HELD, READY, NEEDS_HUMAN = "gh:acme/app#14", "fact:ready", "fact:needs-human"


@pytest.fixture
def github() -> FakeIssues:
    return FakeIssues()


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, github: FakeIssues) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: FakeApp(github))
    reset_settings()
    yield Settings()
    reset_settings()


def _fakes(app: FastAPI, github: FakeIssues) -> FakeTemporal:
    """Temporal records each start in `github.writes` too, so a test sees what came before it."""
    temporal = FakeTemporal()
    real = temporal.start_workflow

    async def start_workflow(
        wf_type: str,
        arg: object,
        *,
        id: str,  # noqa: A002
        task_queue: str,
        **kwargs: Any,  # noqa: ANN401
    ) -> None:
        github.writes.append(("START", id))
        await real(wf_type, arg, id=id, task_queue=task_queue, **kwargs)

    temporal.start_workflow = start_workflow  # type: ignore[method-assign]
    app.state.temporal = temporal
    return temporal


async def test_find_an_issue_and_build_its_run_input(settings: Settings) -> None:
    found = await find_task(settings, list(settings.projects), "gh:acme/app#12", None)
    assert found.check.missing_deps == []
    assert found.check.task.type == "bug"
    spec = run_input(
        replace(found, workflow="standard"), "run-1", keyed("acme", RunnerPoolSettings(name="local"))
    )  # a start routes it first
    assert [(r.full_name, r.branch) for r in spec.repos] == [("acme/app", "fact/gh-12")]
    assert spec.task.key == "gh:acme/app#12"


async def test_start_refuses_open_dependencies_and_unknown_issues(client: AsyncClient) -> None:
    response = await client.post("/api/v1/runs", json={"task_key": "gh:acme/app#13"})
    assert response.status_code == HTTPStatus.CONFLICT, response.text
    assert response.json()["detail"]["missing_deps"] == ["gh:acme/app#12"]
    response = await client.post("/api/v1/runs", json={"task_key": "gh:acme/app#99"})
    assert response.status_code == HTTPStatus.NOT_FOUND


async def test_start_refuses_an_issue_under_a_parent_not_ready(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    response = await client.post("/api/v1/runs", json={"task_key": "gh:acme/app#21"})
    assert response.status_code == HTTPStatus.CONFLICT, response.text
    detail = response.json()["detail"]
    assert detail["not_ready_ancestor"] == "gh:acme/app#20"
    assert "gh:acme/app#20" in detail["message"]

    async def no_temporal(_connection: object, _namespace: str | None = None) -> None:
        raise HTTPException(HTTPStatus.SERVICE_UNAVAILABLE, "no Temporal in this test")

    monkeypatch.setattr(run_start_router, "connect_temporal", no_temporal)
    # forced, the gate no longer refuses: the start goes on to Temporal
    body = {"task_key": "gh:acme/app#21", "override_deps": True}
    response = await client.post("/api/v1/runs", json=body)
    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE, response.text


async def test_start_without_a_github_app_is_a_bad_gateway(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unconfigured(_settings: Settings | None = None) -> None:
        msg = "GitHub App not configured"
        raise GitHubAppConfigError(msg)

    monkeypatch.setattr(github_app, "shared_app", unconfigured)
    body = {"task_key": "gh:acme/app#12", "project": PROJECT}
    response = await client.post("/api/v1/runs", json=body)
    assert response.status_code == HTTPStatus.BAD_GATEWAY
    assert "not configured" in response.json()["detail"]


async def test_fact_run_on_a_held_issue_removes_the_label_before_starting(
    app: FastAPI, client: AsyncClient, github: FakeIssues
) -> None:
    _fakes(app, github)
    response = await client.post("/api/v1/runs", json={"task_key": HELD})
    assert response.status_code == HTTPStatus.CREATED, response.text
    assert github.writes[-2:] == [
        ("DELETE", "/repos/acme/app/issues/14/labels/fact:needs-human"),
        ("START", response.json()["workflow_id"]),
    ]
    assert NEEDS_HUMAN not in github.labels(14)


async def test_start_refuses_an_issue_whose_ancestor_is_blocked(
    app: FastAPI, client: AsyncClient, github: FakeIssues
) -> None:
    github.issues[30] = {"number": 30, "title": "A ready plan", "body": "", "labels": [{"name": READY}]}
    github.issues[31] = {"number": 31, "title": "Its step", "body": "", "labels": [{"name": READY}]}
    github.__post_init__()
    github.parents[31] = 30
    github.blocked_by[30] = [12]  # #12 is open
    response = await client.post("/api/v1/runs", json={"task_key": "gh:acme/app#31"})
    assert response.status_code == HTTPStatus.CONFLICT, response.text
    assert response.json()["detail"]["missing_deps"] == ["gh:acme/app#12"]

    _fakes(app, github)
    body = {"task_key": "gh:acme/app#31", "override_deps": True}
    response = await client.post("/api/v1/runs", json=body)
    assert response.status_code == HTTPStatus.CREATED, response.text


async def test_no_run_starts_on_a_closed_issue(client: AsyncClient, github: FakeIssues) -> None:
    github.issues[12]["state"] = "closed"  # whatever the mirror still says: every start reads the issue again
    response = await client.post("/api/v1/runs", json={"task_key": "gh:acme/app#12"})
    assert response.status_code == HTTPStatus.CONFLICT
    assert "is closed" in response.text
