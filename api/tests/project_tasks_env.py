"""Shared by the Tasks page's API tests: the fake GitHub's issues, the settings that read them, and helpers."""

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fact.api.sync.budget import Deadline
from fact.api.sync.run import sync_pass
from fact.core.github import app as github_app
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
    github.add(12, "fact:idea", READY)  # an idea, whatever else it carries
    return github


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, github: MirrorGitHub) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: FakeApp(github))
    reset_settings()
    yield Settings()
    reset_settings()


async def _mirror(app: FastAPI, github: MirrorGitHub) -> None:
    """Mirror the fake GitHub's issues, as the task sync does: the list reads only the mirror."""
    await sync_pass(app.state.settings, app.state.sessions, FakeApp(github), Deadline(60))  # type: ignore[arg-type]


async def _add_run(client: AsyncClient, n: int, task: str, trigger: str = "manual", **update: str) -> str:
    body = {"workflow_id": f"run-{n}", "project": PROJECT, "task_key": task, "workflow_type": "standard"}
    body["trigger"] = trigger
    run = (await client.post("/api/v1/run-records", json=body)).json()
    if update:
        await client.patch(f"/api/v1/runs/{run['id']}", json=update)
    return run["id"]
