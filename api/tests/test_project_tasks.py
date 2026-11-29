"""The Tasks page's API against the fake GitHub: each open task's state, a task's detail, and Mark ready."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fact.api.mirror.compute import load
from fact.core.github import app as github_app
from fact.core.models import Run
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from issues_env import PROJECT, write_issues_config
from mirror_github import FakeApp, MirrorGitHub

READY, PLANNED, NEEDS_HUMAN = "fact:ready", "fact:planned", "fact:needs-human"
TASKS = f"/api/v1/projects/{PROJECT}/tasks"
T0 = datetime(2026, 1, 1, tzinfo=UTC)
BODY = "Depends on #2\n\n## Acceptance criteria\n\n- [ ] it works\n"


@pytest.fixture
def github() -> MirrorGitHub:
    github = MirrorGitHub()
    github.add(1, READY, "type:bug", body=BODY)  # its dependency is done: ready
    github.add(2, READY, state="closed", reason="completed")  # closed: not listed
    github.add(3, READY, blocked_by=[4])
    github.add(4, PLANNED)
    github.add(5, READY, NEEDS_HUMAN)
    github.add(6, READY)  # has a run in progress
    github.add(7)  # no `fact:*` label: not a task
    github.add(10, PLANNED)  # a planned parent gates its sub-issue
    github.add(11, READY, parent=10)
    return github


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, github: MirrorGitHub) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: FakeApp(github))
    reset_settings()
    yield Settings()
    reset_settings()


async def _add_run(client: AsyncClient, n: int, task: str, **update: str) -> str:
    body = {"workflow_id": f"run-{n}", "project": PROJECT, "task_key": task, "workflow_type": "standard"}
    run = (await client.post("/api/v1/runs", json=body)).json()
    if update:
        await client.patch(f"/api/v1/runs/{run['id']}", json=update)
    return run["id"]


async def test_each_open_task_gets_its_state(client: AsyncClient) -> None:
    await _add_run(client, 1, "gh:acme/app#6")
    failed = await _add_run(client, 2, "gh:acme/app#1", status="finished", outcome="failed")  # ended: not running

    tasks = (await client.get(TASKS)).json()

    states = {t["key"].removeprefix("gh:acme/app"): (t["state"], t["blocked_by"]) for t in tasks}
    assert states == {
        "#1": ("ready", []),
        "#3": ("blocked", ["gh:acme/app#4"]),
        "#4": ("planned", []),
        "#5": ("needs_human", []),
        "#6": ("running", []),
        "#10": ("planned", ["gh:acme/app#11"]),  # its open sub-issue
        "#11": ("blocked", ["gh:acme/app#10"]),  # its parent is not marked ready
    }
    parent = next(t for t in tasks if t["key"] == "gh:acme/app#10")
    assert (parent["sub_issues"], parent["labels"]) == (["gh:acme/app#11"], [PLANNED])
    assert next(t for t in tasks if t["key"] == "gh:acme/app#11")["parent"] == "gh:acme/app#10"
    last = {t["id"]: t["last_run"] and (t["last_run"]["id"], t["last_run"]["outcome"]) for t in tasks}
    assert (last["1"], last["3"]) == ((failed, "failed"), None)


async def test_filters_narrow_the_list(client: AsyncClient) -> None:
    async def keys(**params: str) -> list[str]:
        return sorted(t["id"] for t in (await client.get(TASKS, params=params)).json())

    assert await keys(state="blocked") == ["11", "3"]
    assert await keys(type="bug") == ["1"]
    assert await keys(text="ISSUE 5") == ["5"]
    assert (await client.get(TASKS, params={"state": "nope"})).status_code == 422  # noqa: PLR2004
    assert (await client.get("/api/v1/projects/nope/tasks")).status_code == 404  # noqa: PLR2004


async def test_task_detail_has_its_runs_and_tracker_url(app: FastAPI, client: AsyncClient) -> None:
    first = await _add_run(client, 1, "gh:acme/app#1", status="finished", outcome="failed")
    second = await _add_run(client, 2, "gh:acme/app#1")
    await _add_run(client, 3, "gh:acme/app#3")  # another task's
    async with app.state.sessions() as session:  # fixed times: the wall clock can step back between two requests
        for run_id, minute in ((first, 0), (second, 1)):
            (await session.get_one(Run, run_id)).created_at = T0 + timedelta(minutes=minute)
        await session.commit()

    detail = (await client.get(f"{TASKS}/gh:acme/app%231")).json()

    assert [r["id"] for r in detail["runs"]] == [second, first]  # newest first
    assert detail["url"] == "https://github.test/acme/app/issues/1"
    assert (detail["state"], detail["body"], detail["acceptance_criteria"]) == ("running", BODY, ["it works"])
    assert detail["depends_on"] == ["gh:acme/app#2"]
    assert (await client.get(f"{TASKS}/gh:acme/app%2399")).status_code == 404  # noqa: PLR2004


async def test_mark_ready_adds_the_label_and_mirrors_it(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub
) -> None:
    response = await client.post(f"{TASKS}/gh:acme/app%234/ready")

    assert response.status_code == 200  # noqa: PLR2004
    assert READY in github.issues[4].labels
    assert PLANNED not in github.issues[4].labels  # a planned task becomes a ready one
    assert response.json()["state"] == "ready"
    assert response.json()["labels"] == [READY]
    async with app.state.sessions() as session:
        assert READY in (await load(session))["gh:acme/app#4"].labels
    assert (await client.post(f"{TASKS}/gh:acme/app%232/ready")).status_code == 409  # noqa: PLR2004 - closed
