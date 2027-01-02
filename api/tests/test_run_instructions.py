"""Instructions for the next run: given on a release or Run now, taken by the next start that reaches Temporal, once."""

from collections.abc import AsyncIterator, Iterator
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api.app import create_app
from fact.core.conversation_models import PendingInstruction
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from project_homes import register_homes
from run_start_env import Connection, FailingClient, finish, start, write_config
from sqlalchemy import select
from task_repo import PROJECT
from temporalio.service import RPCError, RPCStatusCode

TASK = "gh:acme/app#6"
RELEASE = f"/api/v1/projects/{PROJECT}/tasks/gh:acme/app%236/release"


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, acme_home)))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def app(settings: Settings) -> AsyncIterator[FastAPI]:
    application = create_app(settings)
    async with application.router.lifespan_context(application):
        await register_homes(settings, application.state.sessions)
        application.state.temporal = Connection(None)
        yield application


async def _pending(app: FastAPI) -> list[tuple[str, str | None]]:
    async with app.state.sessions() as session:
        rows = await session.scalars(select(PendingInstruction).order_by(PendingInstruction.id))
        return [(row.body, row.run_id) for row in rows]


async def test_the_next_started_run_takes_a_releases_and_its_own_instructions_once(
    app: FastAPI, client: AsyncClient
) -> None:
    assert (await client.post(RELEASE, json={"instructions": "  I rotated the key.  "})).status_code == HTTPStatus.OK
    assert (await client.post(RELEASE, json={"instructions": "   "})).status_code == HTTPStatus.OK  # blank: nothing
    assert (await client.post(RELEASE)).status_code == HTTPStatus.OK  # no body, as before
    fake = FailingClient(RPCError("nope", RPCStatusCode.UNAVAILABLE, b""))
    app.state.temporal = Connection(fake)

    failed = await start(client, task_key=TASK)  # never reached Temporal: takes nothing
    assert failed.status_code == HTTPStatus.BAD_GATEWAY, failed.text
    assert await _pending(app) == [("I rotated the key.", None)]
    started = await start(client, task_key=TASK, instructions="Use the new key.")
    assert started.status_code == HTTPStatus.CREATED, started.text
    run_id = started.json()["run_id"]
    await finish(client, run_id, "failed")
    later = await start(client, task_key=TASK)

    got = [[(i.author, i.text) for i in each.instructions] for each in fake.inputs]
    assert got == [
        [("you", "I rotated the key.")],
        [("you", "I rotated the key."), ("you", "Use the new key.")],
        [],  # the following run: none
    ]
    assert later.status_code == HTTPStatus.CREATED, later.text
    assert await _pending(app) == [("I rotated the key.", run_id), ("Use the new key.", run_id)]
    messages = (await client.get(f"/api/v1/runs/{run_id}/conversation")).json()
    assert [(m["run_id"], m["author_type"], m["author"], m["source"], m["body"]) for m in messages] == [
        (run_id, "person", "you", "instructions", "I rotated the key."),
        (run_id, "person", "you", "instructions", "Use the new key."),
    ]


async def test_instructions_over_the_limit_are_refused_not_cut(app: FastAPI, client: AsyncClient) -> None:
    too_long = "x" * 4001

    assert (await client.post(RELEASE, json={"instructions": too_long})).status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    response = await start(client, task_key=TASK, instructions=too_long)

    assert response.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    assert await _pending(app) == []


async def test_starting_again_after_a_failed_start_gives_the_same_text_once(app: FastAPI, client: AsyncClient) -> None:
    fake = FailingClient(RPCError("nope", RPCStatusCode.UNAVAILABLE, b""))
    app.state.temporal = Connection(fake)

    failed = await start(client, task_key=TASK, instructions="Use the new key.")
    assert failed.status_code == HTTPStatus.BAD_GATEWAY, failed.text
    started = await start(client, task_key=TASK, instructions=" Use the new key. ")  # the form still holds it

    assert started.status_code == HTTPStatus.CREATED, started.text
    assert [[i.text for i in each.instructions] for each in fake.inputs] == [["Use the new key."]] * 2  # once each
    assert await _pending(app) == [("Use the new key.", started.json()["run_id"])]
