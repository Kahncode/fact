"""An answer on a task settles its open chat, from the card or the chat alike (`fact.api.chat_answers`)."""

from collections.abc import AsyncIterator, Iterator
from http import HTTPStatus
from pathlib import Path

import pytest
from chat_endings_env import NEEDS_HUMAN, TASK_PATH, add_run, chat, hold, proposal_state
from fact.core.settings import Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import MirrorGitHub
from planning_env import FakeTemporal, planner_settings, planning_app
from task_repo import LATER

PLAN = {"create": [{"ref": "export", "title": "Export runs as CSV"}]}


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    yield planner_settings(tmp_path, acme_home, monkeypatch)
    reset_settings()


@pytest.fixture
def temporal() -> FakeTemporal:
    return FakeTemporal()


@pytest.fixture
async def app(settings: Settings, temporal: FakeTemporal) -> AsyncIterator[FastAPI]:
    async with planning_app(settings, temporal) as application:
        yield application


async def test_reschedule_settles_the_open_chat_its_plan_discarded_its_conversation_kept(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, acme_github: MirrorGitHub
) -> None:
    hold(acme_github)
    run = await chat(app, client, PLAN)
    assert [c["key"] for c in (await client.get("/api/v1/chats")).json()] != []

    released = await client.post(f"{TASK_PATH}/release", json={"instructions": "Retry with the new key."})

    assert released.status_code == HTTPStatus.OK, released.text
    assert temporal.cancelled == [(run["workflow_id"], "answered")]
    assert await proposal_state(app, run["id"]) == "answered"
    assert NEEDS_HUMAN not in acme_github.issues[LATER].labels
    assert (await client.get("/api/v1/chats")).json() == []  # settled: out of the list
    assert len((await client.get(f"/api/v1/runs/{run['id']}/conversation")).json()) == 1  # the conversation stays


async def test_drop_from_the_chat_closes_a_held_task_that_the_card_may_not_drop(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, acme_github: MirrorGitHub
) -> None:
    hold(acme_github)
    run = await chat(app, client, {"create": [], "answer": {"action": "drop"}})

    from_card = await client.post(f"{TASK_PATH}/drop", json={})
    from_chat = await client.post(f"{TASK_PATH}/drop", json={"chat": True})

    assert from_card.status_code == HTTPStatus.CONFLICT  # held: Done or Reschedule answers it there
    assert from_chat.status_code == HTTPStatus.OK, from_chat.text
    issue = acme_github.issues[LATER]
    assert (issue.state, issue.reason) == ("closed", "not_planned")
    assert temporal.cancelled == [(run["workflow_id"], "answered")]


async def test_drop_from_the_chat_is_still_refused_while_another_run_works(
    app: FastAPI, client: AsyncClient, acme_github: MirrorGitHub
) -> None:
    await chat(app, client, PLAN)
    await add_run(client, "impl-1", "manual", "running")

    refused = await client.post(f"{TASK_PATH}/drop", json={"chat": True})

    assert refused.status_code == HTTPStatus.CONFLICT
    assert acme_github.issues[LATER].state == "open"


async def test_a_release_that_is_refused_leaves_the_chat_open(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, acme_github: MirrorGitHub
) -> None:
    hold(acme_github)
    acme_github.issues[LATER].labels.append("type:human")
    run = await chat(app, client, PLAN)

    refused = await client.post(f"{TASK_PATH}/release", json={"instructions": "Retry."})  # no run would take them

    assert refused.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    assert temporal.cancelled == []
    assert await proposal_state(app, run["id"]) is None
