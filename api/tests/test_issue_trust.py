"""
Only issues maintainers wrote, edited and marked ready run (`fact.core.tasks.issue_trust`), against a fake GitHub.

The sync pass judges each ready issue's trust into the mirror, the scheduler never offers an untrusted one, `POST /runs`
reads it again and refuses it, and the pass holds it once with a comment saying who, how and how to release it.
"""

from collections.abc import Iterator
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest
from fact.api.sync.budget import Deadline
from fact.api.sync.full_pass import sync_and_start
from fact.core.enums import NotificationType
from fact.core.github import app as github_app
from fact.core.models import Notification, Run
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from issues_env import BOT, MAINTAINER, PROJECT, write_issues_config
from mirror_github import FakeApp, MirrorGitHub
from mirror_rows import changed_since, load
from scheduler_env import FakeTemporal, connect_runner
from sqlalchemy import select

READY, BUG, NEEDS_HUMAN = "fact:ready", "type:bug", "fact:needs-human"
KEY = "gh:acme/app#1"
STRANGER = "stranger"


@pytest.fixture
def github() -> MirrorGitHub:
    return MirrorGitHub()


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, github: MirrorGitHub) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: FakeApp(github))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def temporal(app: FastAPI) -> FakeTemporal:
    app.state.temporal = FakeTemporal()
    await connect_runner(app.state, f"{PROJECT}/local")
    return app.state.temporal


async def _pass(app: FastAPI, github: MirrorGitHub) -> list[str]:
    """One sync pass, everything GitHub did among its changes, and the starts it made."""
    await changed_since(app)
    report = await sync_and_start(app.state, FakeApp(github), Deadline(60))  # type: ignore[arg-type]
    return report.started


async def _trust(app: FastAPI) -> tuple[str | None, str | None, str | None]:
    async with app.state.sessions() as session:
        row = (await load(session))[KEY.lower()]
        return row.trust, row.untrusted_how, row.untrusted_by


async def _notifications(app: FastAPI) -> list[tuple[str, str]]:
    """Return the `task_held` notifications: a sync pass also keeps the project problems' (no runner connected)."""
    query = select(Notification).where(Notification.notification_type == NotificationType.TASK_HELD)
    async with app.state.sessions() as session:
        return [(n.title, n.body) for n in await session.scalars(query.order_by(Notification.id))]


@pytest.mark.parametrize(
    ("issue", "how"),
    [
        ({"author": STRANGER}, "author"),  # an outsider's issue a maintainer marked ready
        ({"edits": [(STRANGER, 5)]}, "edit"),  # a maintainer's issue an outsider edited after it was marked ready
        ({"labeled_by": STRANGER}, "label"),  # marked ready by someone without write access
    ],
)
async def test_an_untrusted_issue_is_never_offered_and_its_start_is_refused(  # noqa: PLR0913, PLR0917 - fixtures
    app: FastAPI, client: AsyncClient, github: MirrorGitHub, temporal: FakeTemporal, issue: dict[str, Any], how: str
) -> None:
    github.add(1, READY, BUG, **issue)

    assert await _pass(app, github) == []

    assert temporal.started == []
    assert await _trust(app) == ("untrusted", how, STRANGER)
    github.issues[1].labels.remove(NEEDS_HUMAN)  # the hold alone would refuse Run now first
    response = await client.post("/api/v1/runs", json={"task_key": KEY})
    assert response.status_code == HTTPStatus.CONFLICT, response.text
    assert response.json()["detail"]["untrusted"] == how
    assert f"@{STRANGER}" in response.json()["detail"]["message"]


async def test_an_edit_before_the_issue_was_marked_ready_counts_for_nothing(
    app: FastAPI, github: MirrorGitHub, temporal: FakeTemporal
) -> None:
    github.add(1, READY, BUG, edits=[(STRANGER, 0)], labeled_at=1)  # the maintainer reviewed it when marking it ready

    assert await _pass(app, github) == temporal.started == ["run-gh-acme-app-1-1"]


async def test_issues_the_apps_bot_wrote_and_labeled_are_trusted(
    app: FastAPI, github: MirrorGitHub, temporal: FakeTemporal
) -> None:
    github.add(1, READY, BUG, author=BOT, labeled_by=BOT, edits=[(BOT, 5)])  # a planning edit, say

    assert await _pass(app, github) == temporal.started == ["run-gh-acme-app-1-1"]
    assert await _trust(app) == ("trusted", None, None)


async def test_another_bot_is_not_trusted(app: FastAPI, github: MirrorGitHub) -> None:
    github.add(1, READY, BUG, edits=[("helper", 5)], bots=frozenset({BOT, "helper"}))

    assert await _pass(app, github) == []
    assert await _trust(app) == ("untrusted", "edit", "helper")


async def test_an_untrusted_ready_issue_is_held_once_saying_who_how_and_how_to_release_it(
    app: FastAPI, github: MirrorGitHub, temporal: FakeTemporal
) -> None:
    github.add(1, READY, BUG, author=STRANGER)

    await _pass(app, github)
    await _pass(app, github)

    assert {READY, NEEDS_HUMAN} <= set(github.issues[1].labels)
    assert len(github.comments) == 1
    ((_, comment),) = github.comments
    assert f"@{STRANGER}" in comment
    assert "opened" in comment
    assert f"applies `{READY}` again" in comment

    ((title, body),) = await _notifications(app)  # the inbox says it is a trust hold, who and how to release it
    assert "not trusted" in title
    assert f"@{STRANGER}" in body
    assert f"applies `{READY}` again" in body

    github.issues[1].labels.remove(NEEDS_HUMAN)  # a person releases it without changing who wrote it
    await _pass(app, github)
    assert len(github.comments) == 1
    assert temporal.started == []


async def test_a_maintainer_applying_ready_again_after_reviewing_makes_it_ready(
    app: FastAPI, github: MirrorGitHub, temporal: FakeTemporal
) -> None:
    issue = github.add(1, READY, BUG, edits=[(STRANGER, 5)])
    assert await _pass(app, github) == []

    issue.labeled_by, issue.labeled_at = MAINTAINER, 10  # removed and applied again, after the stranger's edit
    issue.labels.remove(NEEDS_HUMAN)
    github._touch(1)  # noqa: SLF001 - GitHub bumps `updated_at` on a label change

    assert await _pass(app, github) == temporal.started == ["run-gh-acme-app-1-1"]
    assert await _trust(app) == ("trusted", None, None)


async def test_an_untrusted_change_after_a_release_is_held_again_once_its_run_ended(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub, temporal: FakeTemporal
) -> None:
    issue = github.add(1, READY, BUG, edits=[(STRANGER, 5)])
    await _pass(app, github)
    issue.labeled_by, issue.labeled_at = MAINTAINER, 10
    issue.labels.remove(NEEDS_HUMAN)
    github._touch(1)  # noqa: SLF001 - GitHub bumps `updated_at` on a label change
    assert await _pass(app, github) == temporal.started == ["run-gh-acme-app-1-1"]

    issue.edits = [*issue.edits, (STRANGER, 15)]  # the same stranger edits it again, while its run goes on
    github._touch(1)  # noqa: SLF001 - GitHub bumps `updated_at` on an edit
    await _pass(app, github)
    assert NEEDS_HUMAN not in github.issues[1].labels  # the run in progress, read from the database, is not held
    assert len(github.comments) == 1

    async with app.state.sessions() as session:
        run_id = await session.scalar(select(Run.id).where(Run.task_key == KEY))
    response = await client.patch(f"/api/v1/runs/{run_id}", json={"status": "finished", "outcome": "succeeded"})
    assert response.status_code == HTTPStatus.OK, response.text
    await _pass(app, github)

    assert NEEDS_HUMAN in github.issues[1].labels
    assert len(github.comments) == 2  # noqa: PLR2004 - one hold per untrusted change


async def test_a_failed_permission_lookup_neither_starts_nor_holds_the_task(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub, temporal: FakeTemporal
) -> None:
    github.add(1, READY, BUG, author=STRANGER)
    github.permission_status = 502

    assert await _pass(app, github) == []

    assert await _trust(app) == (None, None, None)
    assert NEEDS_HUMAN not in github.issues[1].labels
    assert github.comments == []
    response = await client.post("/api/v1/runs", json={"task_key": KEY, "project": PROJECT})
    assert response.status_code == HTTPStatus.BAD_GATEWAY, response.text
    assert temporal.started == []


async def test_a_ready_issue_whose_label_event_github_has_not_shown_yet_waits_for_the_next_pass(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub, temporal: FakeTemporal
) -> None:
    issue = github.add(1, READY, BUG, labeled_by=None)  # created with its labels, read before its timeline filled

    assert await _pass(app, github) == []

    assert await _trust(app) == (None, None, None)
    assert NEEDS_HUMAN not in github.issues[1].labels
    assert github.comments == []
    assert await _notifications(app) == []
    response = await client.post("/api/v1/runs", json={"task_key": KEY, "project": PROJECT})
    assert response.status_code == HTTPStatus.BAD_GATEWAY, response.text

    issue.labeled_by = MAINTAINER  # GitHub shows the event now
    assert await _pass(app, github) == temporal.started == ["run-gh-acme-app-1-1"]
