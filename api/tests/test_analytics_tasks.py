"""
The product events of tasks and the Inbox at their places (`fact.api.analytics_tasks`), through a stub PostHog client.

Each carries the signed-in person, the project as its group, and the time since the task was created in GitHub.
"""

from collections.abc import Iterator
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path

import pytest
from analytics_stub import StubPostHog
from fact.api import organizations
from fact.api.analytics import AnalyticsEvent
from fact.api.sync.budget import Deadline
from fact.api.sync.run import sync_pass
from fact.core.access_models import User
from fact.core.factory_project import DEFAULT_ORGANIZATION
from fact.core.github import app as github_app
from fact.core.models import Notification, Project
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from issues_env import PROJECT, write_issues_config
from mirror_github import FakeApp, MirrorGitHub
from people import cookie_headers, person
from sqlalchemy import select

READY, NEEDS_HUMAN = "fact:ready", "fact:needs-human"
TASKS = f"/api/v1/projects/{PROJECT}/tasks"
CREATED = datetime(2026, 11, 1, tzinfo=UTC)  # every fake issue's creation (`mirror_github`)


@pytest.fixture
def github() -> MirrorGitHub:
    github = MirrorGitHub()
    github.add(1, "fact:idea")
    github.add(3, "fact:planned")
    github.add(5, READY, NEEDS_HUMAN)
    return github


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, github: MirrorGitHub) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: FakeApp(github))
    reset_settings()
    yield Settings()
    reset_settings()


async def _member(app: FastAPI, github: MirrorGitHub) -> tuple[AsyncClient, int, int]:
    """Mirror the issues; return a member's client, their user id and the project's id."""
    await sync_pass(app.state.settings, app.state.sessions, FakeApp(github), Deadline(60))  # type: ignore[arg-type]
    async with app.state.sessions() as session, session.begin():
        row = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert row is not None
        row.organization = (await organizations.ensure(session))[DEFAULT_ORGANIZATION]
        project_id = row.id
    cookie = await person(app, "ada", {PROJECT: "member"}, login="ada")
    async with app.state.sessions() as session:
        user_id = await session.scalar(select(User.id).where(User.supabase_id == "ada"))
    assert user_id is not None
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    client = AsyncClient(transport=transport, base_url="http://test", headers=cookie_headers(cookie, "http://test"))
    return client, user_id, project_id


def _since_created(seconds: object) -> bool:
    return isinstance(seconds, int) and seconds >= (datetime.now(UTC) - CREATED).total_seconds() - 60


@pytest.mark.parametrize(
    ("number", "action", "analytics_event"),
    [
        (3, "ready", AnalyticsEvent.TASK_MARKED_READY),
        (3, "drop", AnalyticsEvent.TASK_DROPPED),
        (5, "release", AnalyticsEvent.TASK_RELEASED),
    ],
)
async def test_a_task_action_sends_its_event_with_the_time_since_the_task_was_created(  # noqa: PLR0913, PLR0917 - the fixtures and the case
    app: FastAPI,
    github: MirrorGitHub,
    posthog: StubPostHog,
    number: int,
    action: str,
    analytics_event: AnalyticsEvent,
) -> None:
    ada, user_id, project_id = await _member(app, github)
    async with ada:
        response = await ada.post(f"{TASKS}/gh:acme/app%23{number}/{action}")

    assert response.status_code == HTTPStatus.OK, response.text
    sent = posthog.one(analytics_event)
    assert (sent.person, sent.groups) == (str(user_id), {"project": str(project_id)})
    assert list(sent.properties) == ["seconds_since_created"]
    assert _since_created(sent.properties["seconds_since_created"])


async def test_a_refused_action_sends_nothing(app: FastAPI, github: MirrorGitHub, posthog: StubPostHog) -> None:
    ada, _, _ = await _member(app, github)
    async with ada:
        response = await ada.post(f"{TASKS}/gh:acme/app%231/ready")  # an idea is never marked ready

    assert response.status_code == HTTPStatus.CONFLICT
    assert posthog.of(AnalyticsEvent.TASK_MARKED_READY) == []


async def _notification(app: FastAPI, project_id: int, notification_type: str, key: str) -> int:
    async with app.state.sessions() as session, session.begin():
        row = Notification(
            project_id=project_id,
            notification_type=notification_type,
            title="Something happened",
            dedupe_key=key,
            created_at=datetime.now(UTC),
        )
        session.add(row)
        await session.flush()
        return row.id


async def test_reading_an_item_that_only_informs_resolves_it_read_by_its_reader(
    app: FastAPI, github: MirrorGitHub, posthog: StubPostHog
) -> None:
    ada, user_id, project_id = await _member(app, github)
    item = await _notification(app, project_id, "run_finished", "r1:finished")
    posthog.sent.clear()

    async with ada:
        response = await ada.post(f"/api/v1/notifications/{item}/read")

    assert response.status_code == HTTPStatus.OK, response.text
    sent = posthog.one(AnalyticsEvent.INBOX_ITEM_RESOLVED)
    assert (sent.person, sent.groups) == (str(user_id), {"project": str(project_id)})
    assert sent.properties["notification_type"] == "run_finished"
    assert sent.properties["how"] == "read"
    assert isinstance(sent.properties["seconds_open"], int)


async def test_an_item_whose_hold_is_released_resolves_by_itself_with_no_person(
    app: FastAPI, github: MirrorGitHub, posthog: StubPostHog
) -> None:
    ada, _, project_id = await _member(app, github)  # #5 is first seen held: its run-less `task_held`
    posthog.sent.clear()

    async with ada:
        await ada.post(f"{TASKS}/gh:acme/app%235/release")

    sent = posthog.one(AnalyticsEvent.INBOX_ITEM_RESOLVED)
    assert (sent.person, sent.groups) == (None, {"project": str(project_id)})
    assert (sent.properties["notification_type"], sent.properties["how"]) == ("task_held", "by_itself")
