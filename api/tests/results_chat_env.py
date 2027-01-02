"""Shared by the results chat tests: open a subject's chat, and have its agent propose an ending."""

from collections.abc import AsyncIterator, Iterator
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest
from fact.core.comparisons import Comparison
from fact.core.models import Project
from fact.core.run_output_keys import PROPOSAL_KEY
from fact.core.settings import Settings, reset_settings
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from people import cookie_headers, person
from planning_env import FakeGitHub, FakeTemporal, add_output, fake_github, planner_settings, planning_app
from scheduler_env import connect_runner
from sqlalchemy import select
from task_repo import PROJECT

CHAT = f"/api/v1/projects/{PROJECT}/results-chat"
SESSIONS = f"/api/v1/projects/{PROJECT}/planning-sessions"
MESSAGE = "Help me decide what to do with these results."

EXPERIMENT = "always"  # acme's, its one variant `on`


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    yield planner_settings(tmp_path, acme_home, monkeypatch)
    reset_settings()


@pytest.fixture
def temporal() -> FakeTemporal:
    return FakeTemporal()


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    return fake_github(monkeypatch)


@pytest.fixture
async def app(settings: Settings, temporal: FakeTemporal) -> AsyncIterator[FastAPI]:
    async with planning_app(settings, temporal) as application:
        await connect_runner(application.state, f"{PROJECT}/local")
        yield application


async def add_comparison(app: FastAPI, setups: list[tuple[str, str]], reference: int = 0) -> str:
    """Record a comparison of the setups (variant, pool) of experiment `always`; return its name for a chat."""
    async with app.state.sessions() as session, session.begin():
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert project is not None
        row = Comparison(
            project_id=project.id,
            experiment=EXPERIMENT,
            variants=[variant for variant, _ in setups],
            pools=[f"{PROJECT}/{pool}" for _, pool in setups],
            reference=reference,
            runs_each=1,
            config_version="cfg-1",
            fact_version="1",
        )
        session.add(row)
        await session.flush()
        return str(row.id)


async def say(client: AsyncClient, subject: str, name: str, message: str = MESSAGE) -> Response:
    """Open a chat on the subject with its first message, as its page does."""
    return await client.post(SESSIONS, json={"message": message, "results": {"subject": subject, "name": name}})


async def open_chat(client: AsyncClient, subject: str, name: str) -> dict[str, str]:
    started = await say(client, subject, name)
    assert started.status_code == HTTPStatus.CREATED, started.text
    return {"key": started.json()["key"], "run_id": started.json()["run"]["run_id"]}


async def read_chat(client: AsyncClient, key: str) -> dict[str, Any]:
    return (await client.get(CHAT, params={"key": key})).json()


async def propose(app: FastAPI, run_id: str, ending: str, **needs: object) -> None:
    """Record what the agent proposes, as its session stores it after a turn."""
    await add_output(app, run_id, PROPOSAL_KEY, {"ending": {"name": ending, "text": "Why.", **needs}})


async def take(client: AsyncClient, run_id: str, how: str, name: str, runs: int | None = None) -> Response:
    body = {"name": name} if runs is None else {"name": name, "runs": runs}
    return await client.post(f"/api/v1/runs/{run_id}/ending/{how}", json=body)


async def as_role(app: FastAPI, role: str) -> AsyncClient:
    """Return a client of a person who holds `role` in the project alone; the caller closes it."""
    async with app.state.sessions() as session, session.begin():
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert project is not None
        project.internal = False  # its roles count outside the factory's own organization
    cookie = await person(app, f"a-{role}", {PROJECT: role})
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    return AsyncClient(transport=transport, base_url="http://test", headers=cookie_headers(cookie, "http://test"))
