"""A chat never releases a hold, and a ready task waits while its chat is open (`planning_env`; `chat_open` too)."""

from collections.abc import AsyncIterator, Iterator
from datetime import datetime, timedelta
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api.candidates import ready_tasks
from fact.api.chat_open_notifications import notify_open_chats, resolve_settled
from fact.api.sync.budget import Deadline
from fact.core.enums import NotificationType
from fact.core.models import Notification
from fact.core.scheduler import Hold
from fact.core.settings import Settings, reset_settings
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import FakeApp, MirrorGitHub
from mirror_rows import changed_since
from pass_env import id_of, sync_pass
from planning_env import (
    ISSUE,
    PROJECT,
    FakeGitHub,
    FakeTemporal,
    discard,
    fake_github,
    plan,
    planner_settings,
    planning_app,
)
from run_start_env import finish, start
from sqlalchemy import select
from task_repo import TASK_REPO

HELD = f"gh:{TASK_REPO}#10"
SAID = datetime.fromisoformat("2026-12-01T12:00:00+00:00")  # when the chat's message was said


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


async def _mirror(app: FastAPI, acme_app: FakeApp) -> None:
    """Mirror acme's issues, as the task sync does."""
    await changed_since(app)
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))


@pytest.fixture(autouse=True)
async def mirrored(app: FastAPI, acme_app: FakeApp) -> None:
    await _mirror(app, acme_app)


async def _chat(client: AsyncClient, key: str) -> str:
    """Start the task's chat and say its first message in it; return its planning run."""
    started = await plan(client, key, "Should this wait for the new API?")
    assert started.status_code == HTTPStatus.CREATED, started.text
    run_id = started.json()["run"]["run_id"]
    said = {"author_type": "person", "author": "Ada", "source": "session", "body": "Should it?", "at": SAID.isoformat()}
    assert (await client.put(f"/api/v1/runs/{run_id}/messages/m1", json=said)).status_code == HTTPStatus.OK
    return run_id


async def _unresolved(app: FastAPI, notification_type: str, key: str) -> list[str]:
    async with app.state.sessions() as session:
        query = select(Notification.dedupe_key).where(
            Notification.notification_type == notification_type,
            Notification.task_key == key,
            Notification.resolved_at.is_(None),
        )
        return list(await session.scalars(query))


async def _hold(app: FastAPI, settings: Settings, key: str) -> Hold | None:
    async with app.state.sessions() as session:
        ready = await ready_tasks(settings, session)
    return next(t.task_hold for t in ready.tasks if t.task_key == key)


async def test_a_chat_leaves_the_hold_and_its_task_held(
    app: FastAPI, client: AsyncClient, acme_github: MirrorGitHub, acme_app: FakeApp
) -> None:
    acme_github.add(10, "fact:ready", "fact:needs-human", "type:feature", body="Do it.")
    await _mirror(app, acme_app)
    held = await _unresolved(app, NotificationType.TASK_HELD, HELD)
    assert len(held) == 1  # the hold's item in the Inbox

    run_id = await _chat(client, HELD)
    await finish(client, run_id, "stopped")  # paused: the chat holds a draft

    assert "fact:needs-human" in acme_github.issues[10].labels
    assert await _unresolved(app, NotificationType.TASK_HELD, HELD) == held


async def test_a_ready_task_holding_a_draft_waits_for_its_chat_until_discarded(
    app: FastAPI, client: AsyncClient, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id = await _chat(client, ISSUE)
    await finish(client, run_id, "stopped")

    assert await _hold(app, settings, ISSUE) == Hold.CHAT_OPEN
    refused = await start(client, task_key=ISSUE, scheduled=True)
    assert refused.status_code == HTTPStatus.CONFLICT
    assert "chat open" in refused.json()["detail"]
    github: FakeGitHub = fake_github(monkeypatch)  # the App that deletes the work branch
    assert (await discard(client, ISSUE)).status_code == HTTPStatus.OK
    assert github.deleted
    assert await _hold(app, settings, ISSUE) is None


async def test_a_chat_opened_during_a_run_that_failed_holds_the_task_from_the_scheduler(
    app: FastAPI, client: AsyncClient, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    work = (await start(client, task_key=ISSUE)).json()["run_id"]
    chat = await _chat(client, ISSUE)
    await finish(client, work, "failed")

    assert await _hold(app, settings, ISSUE) == Hold.CHAT_OPEN
    await finish(client, chat, "stopped")
    fake_github(monkeypatch)
    assert (await discard(client, ISSUE)).status_code == HTTPStatus.OK
    assert await _hold(app, settings, ISSUE) is None


@pytest.mark.parametrize("goes", [True, False], ids=["going", "a draft"])
async def test_run_now_starts_a_ready_task_whose_chat_is_open(client: AsyncClient, *, goes: bool) -> None:
    chat = await _chat(client, ISSUE)
    if not goes:
        await finish(client, chat, "stopped")

    started = await start(client, task_key=ISSUE)

    assert started.status_code == HTTPStatus.CREATED, started.text


async def test_chat_open_is_sent_once_a_day_after_the_last_message_and_resolves_on_a_new_one(
    app: FastAPI, client: AsyncClient
) -> None:
    run_id = await _chat(client, ISSUE)
    await finish(client, run_id, "stopped")

    async with app.state.sessions() as session:
        acme = await id_of(session, PROJECT)
        assert await notify_open_chats(session, SAID + timedelta(hours=23), acme) == []
        assert await notify_open_chats(session, SAID + timedelta(hours=24), acme) == [ISSUE]
        assert await notify_open_chats(session, SAID + timedelta(hours=48), acme) == []  # once per last message
        await session.commit()
    assert len(await _unresolved(app, NotificationType.CHAT_OPEN, ISSUE)) == 1

    resumed = await plan(client, ISSUE, "Yes: wait for it.")  # a message resumes the draft

    assert resumed.status_code == HTTPStatus.CREATED, resumed.text
    assert await _unresolved(app, NotificationType.CHAT_OPEN, ISSUE) == []


async def test_chat_open_is_sent_again_when_the_chat_holds_the_task_after_a_run_that_failed(
    app: FastAPI, client: AsyncClient, settings: Settings
) -> None:
    await finish(client, await _chat(client, ISSUE), "stopped")
    async with app.state.sessions() as session:
        acme = await id_of(session, PROJECT)
        assert await notify_open_chats(session, SAID + timedelta(hours=25), acme) == [ISSUE]
        await session.commit()

    work = (await start(client, task_key=ISSUE)).json()["run_id"]
    async with app.state.sessions() as session:
        assert await notify_open_chats(session, SAID + timedelta(hours=26), acme) == []  # the run goes: nothing waits
    await finish(client, work, "failed")

    assert await _hold(app, settings, ISSUE) == Hold.CHAT_OPEN
    async with app.state.sessions() as session:
        assert await notify_open_chats(session, SAID + timedelta(hours=99), acme) == [ISSUE]
        assert await notify_open_chats(session, SAID + timedelta(hours=100), acme) == []  # once per run
        await session.commit()
    assert len(await _unresolved(app, NotificationType.CHAT_OPEN, ISSUE)) == 1


@pytest.mark.parametrize("settle", ["committed", "not_ready", "run_now"])
async def test_chat_open_resolves_once_the_chat_is_settled_or_the_task_starts_or_is_not_ready(
    app: FastAPI, client: AsyncClient, settle: str
) -> None:
    run_id = await _chat(client, ISSUE)
    if settle != "committed":
        await finish(client, run_id, "stopped")
    async with app.state.sessions() as session:
        acme = await id_of(session, PROJECT)
        assert await notify_open_chats(session, SAID + timedelta(days=1), acme) == [ISSUE]
        await session.commit()

    if settle == "committed":
        await finish(client, run_id, "succeeded")
    elif settle == "run_now":
        assert (await start(client, task_key=ISSUE)).status_code == HTTPStatus.CREATED
    else:
        async with app.state.sessions() as session:
            row = await session.scalar(select(MirroredTask).where(MirroredTask.key == ISSUE))
            assert row is not None
            row.labels = ["type:feature"]  # `fact:ready` removed
            assert await resolve_settled(session, await id_of(session, PROJECT)) == 1
            await session.commit()

    assert await _unresolved(app, NotificationType.CHAT_OPEN, ISSUE) == []


async def test_a_held_task_shows_its_chat_open_until_discarded_then_the_run_that_held_it(
    app: FastAPI, client: AsyncClient, acme_github: MirrorGitHub, acme_app: FakeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    acme_github.add(10, "fact:ready", "type:feature", body="Do it.")
    await _mirror(app, acme_app)
    failed = (await start(client, task_key=HELD)).json()["run_id"]
    await finish(client, failed, "failed")
    acme_github.issues[10].labels.append("fact:needs-human")  # the run's end held it
    await _mirror(app, acme_app)
    chat = await _chat(client, HELD)
    await finish(client, chat, "stopped")

    assert await _row(client, HELD) == (chat, True, failed)
    fake_github(monkeypatch)
    assert (await discard(client, HELD)).status_code == HTTPStatus.OK
    assert await _row(client, HELD) == (chat, False, failed)


async def _row(client: AsyncClient, key: str) -> tuple[str, bool | None, str | None]:
    """Return the task's newest run on the Tasks list, whether its chat is open, and the run its hold comes from."""
    listed = await client.get(f"/api/v1/projects/{PROJECT}/tasks")
    assert listed.status_code == HTTPStatus.OK, listed.text
    row = next(t for t in listed.json()["tasks"] if t["key"] == key)
    work = row["last_work_run"]
    return row["last_run"]["id"], row["last_run"]["chat_open"], work and work["id"]
