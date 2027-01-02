"""A task's actions when GitHub takes the change but the read after it fails (`fact.api.write_through`)."""

from http import HTTPStatus

import httpx
import pytest
from fact.api import write_through
from fastapi import FastAPI
from httpx import AsyncClient
from issues_env import PROJECT
from mirror_github import MirrorGitHub
from mirror_rows import load, to_read
from project_tasks_env import NEEDS_HUMAN, PLANNED, READY, TASKS, _mirror, settings  # noqa: F401 - fixtures

HUMAN = "type:human"


@pytest.fixture
def github() -> MirrorGitHub:
    github = MirrorGitHub()
    github.add(4, PLANNED)
    github.add(5, READY, NEEDS_HUMAN)
    github.add(24, READY, blocked_by=[25])  # waits only on the human task
    github.add(25, HUMAN, NEEDS_HUMAN)
    return github


@pytest.fixture
def offered(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Return the projects whose ready tasks the failed read's fallback offers."""
    projects: list[str] = []

    async def start_ready(_state: object, project: str) -> None:
        projects.append(project)

    monkeypatch.setattr(write_through, "start_ready", start_ready)
    return projects


async def _held(client: AsyncClient) -> set[str]:
    params = {"notification_type": "task_held", "resolved": "false"}
    return {n["task_key"] for n in (await client.get("/api/v1/notifications", params=params)).json()["items"]}


@pytest.mark.parametrize(
    ("number", "action", "state", "reason"),
    [
        (4, "ready", "open", None),
        (5, "release", "open", None),
        (25, "release", "closed", "completed"),  # Done on a human task
        (25, "drop", "closed", "not_planned"),
    ],
)
async def test_the_row_takes_what_was_written_though_the_read_after_it_failed(  # noqa: PLR0913, PLR0917 - fixtures
    app: FastAPI,
    client: AsyncClient,
    github: MirrorGitHub,
    offered: list[str],
    monkeypatch: pytest.MonkeyPatch,
    number: int,
    action: str,
    state: str,
    reason: str | None,
) -> None:
    await _mirror(app, github)
    monkeypatch.setattr(github, "_graphql", lambda _request: httpx.Response(502, json={"message": "Bad Gateway"}))
    key = f"gh:acme/app#{number}"

    response = await client.post(f"{TASKS}/gh:acme/app%23{number}/{action}")

    assert response.status_code == HTTPStatus.OK, response.text
    async with app.state.sessions() as session:
        rows = await load(session)
    assert (rows[key].state, rows[key].close_reason) == (state, reason)
    assert set(rows[key].labels) == set(github.issues[number].labels)
    assert key not in await _held(client)
    assert await to_read(app) == {key}
    assert offered == [PROJECT]
    if reason == "completed":
        assert rows["gh:acme/app#24"].waiting_on == []
