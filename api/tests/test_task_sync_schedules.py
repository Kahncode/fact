"""Scheduled tasks in the task sync: each enabled `.fact/schedules/<name>.yaml` is a mirror row `fact:<project>/<name>`."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fact.api.mirror import store
from fact.api.sync.budget import Deadline
from fact.api.sync.run import sync_pass
from fact.core.models import MirroredTask, Project, Run
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from scheduler_env import write_config
from sqlalchemy import select
from task_repo import PROJECT, write

KEY = f"fact:{PROJECT}/a"
SCHEDULE = """title: Nightly dependency bump
cron: "0 3 * * *"
workflow: standard
body: Bump the dependencies.
priority: high
type: chore
"""


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, checkout)))
    reset_settings()
    yield Settings()
    reset_settings()


async def _row(app: FastAPI) -> MirroredTask | None:
    await sync_pass(app.state.settings, app.state.sessions, None, Deadline(60))
    async with app.state.sessions() as session:
        return await store.find(session, KEY)


async def test_a_schedule_file_is_mirrored_with_its_fields(app: FastAPI, checkout: Path) -> None:
    write(checkout, {".fact/schedules/a.yaml": SCHEDULE})

    row = await _row(app)

    assert row is not None
    got = (row.project, row.title, row.priority, row.work_type, row.cron, row.workflow, row.body, row.state)
    assert got == (
        PROJECT,
        "Nightly dependency bump",
        "high",
        "chore",
        "0 3 * * *",
        "standard",
        "Bump the dependencies.",
        "open",
    )
    assert row.source_path == ".fact/schedules/a.yaml"
    assert row.due_since is None


async def test_labels_survive_a_pass(app: FastAPI, checkout: Path) -> None:
    write(checkout, {".fact/schedules/a.yaml": SCHEDULE})
    await _row(app)
    async with app.state.sessions() as session:
        row = await store.find(session, KEY)
        assert row is not None
        row.labels = ["fact:needs-human"]
        await session.commit()

    row = await _row(app)

    assert row is not None
    assert row.labels == ["fact:needs-human"]


@pytest.mark.parametrize("change", ["delete", "disable"])
async def test_a_file_gone_or_disabled_leaves_the_mirror_and_unlinks_its_runs(
    app: FastAPI, checkout: Path, change: str
) -> None:
    path = checkout / ".fact/schedules/a.yaml"
    write(checkout, {".fact/schedules/a.yaml": SCHEDULE})
    row = await _row(app)
    assert row is not None
    async with app.state.sessions() as session:
        project_id = await session.scalar(select(Project.id).where(Project.name == PROJECT))
        session.add(
            Run(
                id="r1",
                workflow_id="run-fact-acme-a-1",
                project_id=project_id,
                task_key=KEY,
                task_id=row.id,
                workflow_type="standard",
            )
        )
        await session.commit()

    if change == "delete":
        path.unlink()
    else:
        path.write_text(SCHEDULE + "enabled: false\n", encoding="utf-8")

    assert await _row(app) is None
    async with app.state.sessions() as session:
        run = await session.get(Run, "r1")
        assert run is not None
        assert (run.task_key, run.task_id) == (KEY, None)


async def test_an_invalid_file_keeps_its_row(app: FastAPI, checkout: Path) -> None:
    write(checkout, {".fact/schedules/a.yaml": SCHEDULE})
    await _row(app)

    write(checkout, {".fact/schedules/a.yaml": "title: no cron\n"})

    row = await _row(app)
    assert row is not None
    assert row.cron == "0 3 * * *"
