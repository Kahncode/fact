"""An internal task (a scheduled task) over HTTP: the worker writes its labels on its row, Release removes the hold."""

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fact.api.mirror import store
from fact.core.github import app as github_app
from fact.core.models import MirroredTask
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from issues_env import PROJECT, write_issues_config
from mirror_github import FakeApp, MirrorGitHub

NEEDS_HUMAN = "fact:needs-human"
KEY = f"fact:{PROJECT}/a"


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: FakeApp(MirrorGitHub()))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def row(app: FastAPI) -> None:
    async with app.state.sessions() as session:
        session.add(
            MirroredTask(
                key=KEY, project=PROJECT, title="Nightly", state="open", labels=[], priority="low", cron="0 3 * * *"
            )
        )
        await session.commit()


async def _labels(app: FastAPI) -> list[str]:
    async with app.state.sessions() as session:
        found = await store.find(session, KEY)
        assert found is not None
        return found.labels


@pytest.mark.usefixtures("row")
async def test_a_held_scheduled_task_is_released_on_its_row(app: FastAPI, client: AsyncClient) -> None:
    held = await client.post(f"/api/v1/tasks/{KEY}/labels", json={"add": [NEEDS_HUMAN]})  # a run end, from the worker
    assert held.status_code == 200  # noqa: PLR2004
    assert await _labels(app) == [NEEDS_HUMAN]

    released = await client.post(f"/api/v1/projects/{PROJECT}/tasks/{KEY}/release")

    assert released.status_code == 200  # noqa: PLR2004
    assert released.json()["state"] != "needs_human"
    assert await _labels(app) == []


@pytest.mark.usefixtures("row")
async def test_labels_go_only_to_an_internal_task_with_a_row(client: AsyncClient) -> None:
    assert (await client.post(f"/api/v1/tasks/fact:{PROJECT}/gone/labels", json={})).status_code == 404  # noqa: PLR2004
    assert (await client.post("/api/v1/tasks/gh:acme/app%231/labels", json={})).status_code == 422  # noqa: PLR2004
    assert (
        await client.post(f"/api/v1/projects/{PROJECT}/tasks/fact:other/a/release")
    ).status_code == 404  # noqa: PLR2004


@pytest.mark.usefixtures("row")
async def test_a_scheduled_task_carries_its_schedule_computed_from_its_cron_without_temporal(
    client: AsyncClient,
) -> None:
    listed = (await client.get(f"/api/v1/projects/{PROJECT}/tasks")).json()
    page = (await client.get(f"/api/v1/projects/{PROJECT}/tasks/{KEY}")).json()

    schedule = next(t["schedule"] for t in listed if t["key"] == KEY)
    assert page["schedule"] == schedule
    assert schedule["cron"] == "0 3 * * *"
    assert schedule["next_fire_from"] == "cron"
    assert datetime.fromisoformat(schedule["next_fire"]).astimezone(UTC).hour == 3  # noqa: PLR2004
    assert schedule["file_url"] == "https://github.com/acme/app/blob/HEAD/.fact/schedules/a.yaml"


@pytest.mark.usefixtures("settings")
async def test_a_scheduled_task_with_a_prompt_file_shows_its_text_as_the_body(
    app: FastAPI, client: AsyncClient, tmp_path: Path
) -> None:
    prompts = tmp_path / "home" / ".fact" / "prompts"
    prompts.mkdir(parents=True)
    (prompts / "nightly.md").write_text("Bump the dependencies.", encoding="utf-8")
    async with app.state.sessions() as session:
        session.add(
            MirroredTask(
                key=KEY,
                project=PROJECT,
                title="Nightly",
                state="open",
                labels=[],
                priority="low",
                cron="0 3 * * *",
                prompt="nightly",
            )
        )
        await session.commit()

    page = (await client.get(f"/api/v1/projects/{PROJECT}/tasks/{KEY}")).json()

    assert page["body"] == "Bump the dependencies."
