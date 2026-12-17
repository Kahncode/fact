"""A chat's choices (`fact.api.chat_choices`): served for the picker, each off with why, a bad pick refused at start."""

from collections.abc import AsyncIterator, Iterator
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.core.chat_choices import StepChoices, choice_spec
from fact.core.models import Project
from fact.core.settings import Settings, reset_settings
from fact.sdk import claude_code, codex
from fastapi import FastAPI
from httpx import AsyncClient
from planning_env import FakeTemporal, add_output, new_task, planner_settings, planning_app
from run_start_env import finish
from sqlalchemy import select
from task_repo import PROJECT

CHOICES = StepChoices(
    workflow="plan",
    step="plan",
    choices=(
        choice_spec("Opus", claude_code(model="opus")),
        choice_spec("Sonnet", claude_code(model="sonnet")),
        choice_spec("GPT", codex()),
    ),
)


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    yield planner_settings(tmp_path, checkout, monkeypatch)
    reset_settings()


@pytest.fixture
def temporal() -> FakeTemporal:
    return FakeTemporal()


@pytest.fixture
async def app(settings: Settings, temporal: FakeTemporal) -> AsyncIterator[FastAPI]:
    async with planning_app(settings, temporal) as application:
        yield application


async def _report(app: FastAPI) -> None:
    """Record the choices as a runner lacking Codex's key reports them with the version."""
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert project is not None
        project.chat_choices = [CHOICES.model_dump(mode="json")]
        project.choices_missing = ["CODEX_API_KEY"]
        await session.commit()


def _offs(body: dict) -> dict[str, str | None]:
    return {c["name"]: c["off"] for c in body["choices"]}


async def test_a_new_chat_offers_every_choice_but_one_missing_a_secret_and_starts_on_its_pick(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    unreported = (await client.get(f"/api/v1/projects/{PROJECT}/chat-choices")).json()
    assert unreported["step"] is None  # a step without choices: no picker
    await _report(app)

    offered = (await client.get(f"/api/v1/projects/{PROJECT}/chat-choices")).json()
    refused = await client.post(
        f"/api/v1/projects/{PROJECT}/planning-sessions", json={"message": "An idea", "choice": "GPT"}
    )
    started = await client.post(
        f"/api/v1/projects/{PROJECT}/planning-sessions", json={"message": "An idea", "choice": "Sonnet"}
    )

    assert (offered["pick"], offered["started"]) == ("Opus", False)
    assert _offs(offered) == {"Opus": None, "Sonnet": None, "GPT": "CODEX_API_KEY is not set on the runner"}
    assert (refused.status_code, refused.json()["detail"]) == (
        HTTPStatus.CONFLICT,
        "CODEX_API_KEY is not set on the runner",
    )
    assert started.status_code == HTTPStatus.CREATED, started.text
    spec = temporal.started[-1][1]
    assert (spec.choice, spec.choices_missing) == ("Sonnet", {"GPT": ["CODEX_API_KEY"]})


async def test_a_draft_keeps_its_pick_and_refuses_another_harness_s(app: FastAPI, client: AsyncClient) -> None:
    await _report(app)
    draft = await new_task(client)
    run_id = draft["run"]["run_id"]
    await add_output(
        app, run_id, "session", {"run_id": run_id, "stage_id": "plan", "session_id": "s-1", "choice": "Sonnet"}
    )
    await finish(client, run_id, "stopped")

    offered = (await client.get(f"/api/v1/runs/{run_id}/chat/choices")).json()
    key = draft["key"]
    refused = await client.post(
        f"/api/v1/projects/{PROJECT}/tasks/{key}/plan", json={"message": "Go on", "choice": "GPT"}
    )

    assert (offered["pick"], offered["started"]) == ("Sonnet", True)
    assert _offs(offered)["GPT"] == "New chat only: this one runs on Claude Code"
    assert (refused.status_code, refused.json()["detail"]) == (
        HTTPStatus.CONFLICT,
        "New chat only: this one runs on Claude Code",
    )
