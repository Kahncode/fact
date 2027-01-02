"""A task's chat and its own run go side by side, and a chat goes on after its task closed (`chat_history_env`)."""

import asyncio
from collections.abc import AsyncIterator, Iterator
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest
from chat_history_env import ANSWERED, DISCARDED, add_session, add_task, planned
from fact.api.mirror.store import find
from fact.core.model_columns import utcnow
from fact.core.settings import Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import MirrorGitHub
from planning_env import ISSUE, PROPOSAL, FakeTemporal, discard, fake_github, plan, planner_settings, planning_app
from run_start_env import start
from scheduler_env import connect_runner
from task_repo import NEXT, PROJECT

CREATED = "gh:acme/home#40"
PR = {"repo": "acme/home", "number": 12, "url": "https://github.test/acme/home/pull/12", "head_sha": "abc"}
IN_REVIEW: dict[str, tuple[str | None, dict[str, Any]]] = {"change_set": ("open", {"prs": [PR]})}
DRAFT: dict[str, tuple[str | None, dict[str, Any]]] = {"proposal": (None, PROPOSAL)}
CHATS = f"/api/v1/projects/{PROJECT}/chats"
TASK = f"/api/v1/projects/{PROJECT}/tasks/{ISSUE.replace('#', '%23')}"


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


async def _run_statuses(client: AsyncClient) -> dict[str, str]:
    return {run["id"]: run["status"] for run in (await client.get(TASK)).json()["runs"]}


@pytest.mark.parametrize(
    ("outcome", "outputs"),
    [("succeeded", planned(CREATED)), ("stopped", ANSWERED), ("stopped", {"proposal": ("ended", {})})],
    ids=["committed", "answered", "ended"],
)
async def test_a_follow_up_starts_the_tasks_next_planning_run_beside_its_work(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, outcome: str, outputs: dict[str, Any]
) -> None:
    await add_task(app, ISSUE, state="open")
    await add_session(app, "chat", ISSUE, 5, outcome, outputs=outputs, said=(("agent", "One file per project."),))
    await add_session(app, "work", ISSUE, 6, None, trigger="scheduler")

    followed = await plan(client, ISSUE, "And as JSON?")

    assert followed.status_code == HTTPStatus.CREATED, followed.text
    assert followed.json()["key"] == ISSUE
    spec = temporal.started[-1][1]
    assert spec.resume_message is not None
    assert spec.resume_message.text == "And as JSON?"
    assert "One file per project." in spec.opening_context
    assert (CREATED in spec.opening_context) == (outcome == "succeeded")
    assert "Run `work` works on" in spec.opening_context  # where a correction goes
    assert (await _run_statuses(client))["work"] == "running"
    assert temporal.cancelled == []


@pytest.mark.parametrize("state", ["open", "closed"])
async def test_a_chat_whose_pr_is_open_goes_on_whatever_its_task_does(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, acme_github: MirrorGitHub, state: str
) -> None:
    await add_task(app, ISSUE, state="open")
    await add_session(app, "chat", ISSUE, 5, outputs=IN_REVIEW)
    if state == "closed":
        await _close(app, acme_github)
    else:
        await add_session(app, "work", ISSUE, 6, None, trigger="scheduler")

    went_on = await plan(client, ISSUE, "Address the review.")

    assert went_on.status_code == HTTPStatus.CREATED, went_on.text
    spec = temporal.started[-1][1]
    assert str(PR["url"]) in spec.opening_context
    assert spec.task_closed == (state == "closed")
    assert ("is closed, and this chat goes on after it" in spec.opening_context) == (state == "closed")


async def test_a_chat_that_goes_on_after_its_task_closed_is_listed_until_settled(
    app: FastAPI, client: AsyncClient, acme_github: MirrorGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    await add_task(app, ISSUE, state="open")
    await add_session(app, "chat", ISSUE, 5, "stopped", outputs=DRAFT)
    assert [chat["run_id"] for chat in (await client.get(CHATS)).json()] == ["chat"]
    await _close(app, acme_github)
    assert (await client.get(CHATS)).json() == []  # the closing settled the chat open then

    went_on = (await plan(client, ISSUE, "One more thing.")).json()["run"]["run_id"]
    ended = {"status": "finished", "outcome": "stopped", "started_at": "2026-12-02T00:00:00Z"}
    assert (await client.patch(f"/api/v1/runs/{went_on}", json=ended)).status_code == HTTPStatus.OK

    assert [chat["run_id"] for chat in (await client.get(CHATS)).json()] == [went_on]
    fake_github(monkeypatch)  # the App that deletes the work branch
    assert (await discard(client, ISSUE)).status_code == HTTPStatus.OK
    assert (await client.get(CHATS)).json() == []


async def _close(app: FastAPI, github: MirrorGitHub) -> None:
    """Close the issue on GitHub, and in the mirror as the task sync does."""
    github.issues[NEXT].state, github.issues[NEXT].reason = "closed", "completed"
    async with app.state.sessions() as session, session.begin():
        row = await find(session, ISSUE)
        assert row is not None
        row.close("completed", utcnow())


@pytest.mark.parametrize("outputs", [None, DISCARDED], ids=["no chat", "a discarded one"])
async def test_a_closed_task_starts_no_chat_afresh(
    app: FastAPI,
    client: AsyncClient,
    temporal: FakeTemporal,
    acme_github: MirrorGitHub,
    outputs: dict[str, Any] | None,
) -> None:
    await add_task(app, ISSUE, state="open")
    await _close(app, acme_github)
    if outputs is not None:
        await add_session(app, "chat", ISSUE, 5, "stopped", outputs=outputs)

    refused = await plan(client, ISSUE, "Hello?")

    assert refused.status_code == HTTPStatus.CONFLICT
    assert "is closed" in refused.json()["detail"]
    assert temporal.started == []


async def test_a_task_takes_one_run_of_each_sort_at_a_time(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await connect_runner(app.state)
    chats = await asyncio.gather(plan(client, ISSUE, "First."), plan(client, ISSUE, "Second."))
    work = await asyncio.gather(start(client, task_key=ISSUE), start(client, task_key=ISSUE))

    for answers in (chats, work):  # whichever won, its own sort alone refuses the other
        refused, started = sorted(answers, key=lambda answer: answer.status_code, reverse=True)
        assert (refused.status_code, started.status_code) == (HTTPStatus.CONFLICT, HTTPStatus.CREATED), refused.text
    assert len(temporal.started) == len([chats, work])


async def test_a_draft_outlives_a_work_run_that_followed_it(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await add_task(app, ISSUE, state="open")
    await add_session(app, "chat", ISSUE, 5, "stopped", outputs=DRAFT, said=(("agent", "Which columns?"),))
    asked = (("agent", "May I use the new API?"),)  # its gate's question, which nobody asks in the chat
    await add_session(app, "work", ISSUE, 6, None, trigger="scheduler", said=asked)

    [chat] = (await client.get(CHATS)).json()
    resumed = await plan(client, ISSUE, "The ones shown.")

    assert (chat["run_id"], chat["last_message"]) == ("chat", "Which columns?")
    assert resumed.status_code == HTTPStatus.CREATED, resumed.text
    assert temporal.started[-1][1].proposal == PROPOSAL


async def test_the_task_reads_as_its_work_while_both_go(app: FastAPI, client: AsyncClient) -> None:
    await add_task(app, ISSUE, state="open")
    await add_session(app, "work", ISSUE, 5, None, trigger="scheduler")
    await add_session(app, "chat", ISSUE, 6, None, said=(("person", "Hello"),))

    listed = f"/api/v1/projects/{PROJECT}/tasks"
    shown = {
        state: [
            row["last_run"]["id"] for row in (await client.get(listed, params={"shown_state": state})).json()["tasks"]
        ]
        for state in ("running", "planning")
    }

    assert shown == {"running": ["work"], "planning": []}
    page = (await client.get(TASK)).json()
    assert (page["state"], page["last_run"]["id"]) == ("running", "work")


async def test_the_next_work_run_gets_the_last_ones_note_though_a_chat_ended_since(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await connect_runner(app.state)
    work = (await start(client, task_key=ISSUE)).json()["run_id"]
    ended = {"status": "finished", "outcome": "needs_human", "started_at": "2026-11-01T00:00:00Z"}
    await client.patch(f"/api/v1/runs/{work}", json=ended)
    await client.patch(f"/api/v1/runs/{work}", json={"handoff_note": "## Handoff"})
    chat = (await plan(client, ISSUE, "Why?")).json()["run"]["run_id"]
    await client.patch(f"/api/v1/runs/{chat}", json=ended | {"outcome": "succeeded"})
    await client.patch(f"/api/v1/runs/{chat}", json={"handoff_note": "## The chat's"})

    again = await start(client, task_key=ISSUE)

    assert again.status_code == HTTPStatus.CREATED, again.text
    assert temporal.started[-1][1].handoff_run_id == work
