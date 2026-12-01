"""A `files` task source in the task sync: read whole each pass, from `origin/<default branch>`."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fact.api.mirror.compute import load
from fact.api.sync.budget import Deadline
from fact.api.sync.run import sync_pass
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from scheduler_env import write_config
from task_repo import git, task_file, write


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, checkout)))
    reset_settings()
    yield Settings()
    reset_settings()


async def _waiting(app: FastAPI) -> dict[str, list[str]]:
    await sync_pass(app.state.settings, app.state.sessions, None, Deadline(60))
    async with app.state.sessions() as session:
        return {k: r.waiting_on for k, r in (await load(session)).items()}


async def test_ready_file_tasks_are_mirrored_and_leave_once_done(app: FastAPI, checkout: Path) -> None:
    assert await _waiting(app) == {
        "task:m1-02": [],
        "task:m1-03": ["task:M1-02"],
        "task:m2-01": [],
        "task:m2-02": [],
    }

    write(checkout, {"tasks/M2/01-next.md": task_file("M2-01", [], status="done")})
    git(checkout, "commit", "-am", "M2-01 done")
    git(checkout, "push", "origin", "main")

    assert set(await _waiting(app)) == {"task:m1-02", "task:m1-03", "task:m2-02"}


async def test_a_file_tasks_row_keeps_the_files_body(app: FastAPI) -> None:
    await sync_pass(app.state.settings, app.state.sessions, None, Deadline(60))

    async with app.state.sessions() as session:
        assert (await load(session))[
            "task:m1-02"
        ].body == "## Goal\n\nDo it.\n\n## Acceptance criteria\n\n- [ ] it works"
