"""
A quiet project (`fact.api.quiet`): paused, with no run or chat open.

The sync skips it, its webhooks are dropped, its runners stop serving it, and opening it catches it up from GitHub.
"""

import json
from collections.abc import Iterator
from datetime import timedelta
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api.auth import pool_tokens
from fact.api.auth.webhook import signature
from fact.api.quiet import LEAVE_OUT_AFTER, READ_AGAIN, QuietRepositories
from fact.api.sync.budget import Deadline
from fact.core.github import app as github_app
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.task_mirror_models import MirroredTask
from fact.core.webhook_models import WebhookDelivery
from fastapi import FastAPI
from httpx import AsyncClient, Response
from issues_env import PROJECT, write_issues_config
from mirror_github import REPO, FakeApp, MirrorGitHub
from mirror_rows import ask_comparison, changed_since, load
from pass_env import pass_projects, sync_pass
from scheduler_env import FakeTemporal, add_run
from sqlalchemy import event, func, select, update

SECRET = "webhook-secret-for-tests"  # noqa: S105
KEY = "gh:acme/app#1"
CATCH_UP = f"/api/v1/projects/{PROJECT}/catch-up"


@pytest.fixture
def github() -> MirrorGitHub:
    return MirrorGitHub()


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, github: MirrorGitHub) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    monkeypatch.setenv("FACT_GITHUB_WEBHOOKS", "true")
    monkeypatch.setenv("FACT_GITHUB_WEBHOOK_SECRET", SECRET)
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: FakeApp(github))
    reset_settings()
    yield Settings()
    reset_settings()


async def _pause(app: FastAPI) -> None:
    async with app.state.sessions() as session:
        await session.execute(update(Project).where(Project.name == PROJECT).values(paused=True))
        await session.commit()


async def _pass(app: FastAPI, github: MirrorGitHub) -> None:
    await sync_pass(app.state.settings, app.state.sessions, FakeApp(github), Deadline(60))  # type: ignore[arg-type]


async def _state(app: FastAPI) -> str | None:
    async with app.state.sessions() as session:
        return (await load(session))[KEY].state


async def test_the_sync_asks_github_and_temporal_nothing_for_a_quiet_project(
    app: FastAPI, github: MirrorGitHub
) -> None:
    github.add(1, "fact:ready", "type:bug")
    await _pass(app, github)
    await _pause(app)
    github.requests.clear()
    app.state.temporal = temporal = FakeTemporal()

    await pass_projects(app.state, FakeApp(github), Deadline(60))  # type: ignore[arg-type]

    assert github.requests == []
    assert [n for n in temporal.namespaces if n and PROJECT in n] == []


async def test_a_paused_project_with_a_run_open_is_still_synced(
    app: FastAPI, github: MirrorGitHub, client: AsyncClient
) -> None:
    github.add(1, "fact:ready", "type:bug")
    await _pass(app, github)
    await _pause(app)
    await add_run(client, 1, KEY, project=PROJECT, status="running")
    github.issues[1].state = "closed"
    await ask_comparison(app)

    await _pass(app, github)

    assert await _state(app) == "closed"


async def _deliver(client: AsyncClient, delivery: str, secret: str = SECRET) -> Response:
    issue = {"number": 1, "repository_url": f"https://api.github.test/repos/{REPO}"}
    body = json.dumps({"repository": {"full_name": REPO}, "action": "opened", "issue": issue}).encode()
    headers = {
        "X-GitHub-Event": "issues",
        "X-GitHub-Delivery": delivery,
        "X-Hub-Signature-256": signature(secret, body),
        "Content-Type": "application/json",
    }
    return await client.post("/api/v1/github/webhook", content=body, headers=headers)


async def test_a_quiet_repositorys_deliveries_are_answered_without_a_query(app: FastAPI, client: AsyncClient) -> None:
    await _pause(app)
    now = 0.0
    app.state.quiet_repositories = QuietRepositories(app.state.sessions, clock=lambda: now)
    await _deliver(client, "d-1")  # the process reads the list
    queries: list[str] = []

    def count(*args: object) -> None:
        queries.append(str(args[2]))

    event.listen(app.state.engine.sync_engine, "before_cursor_execute", count)
    answered = [(await _deliver(client, f"d-{n}")).status_code for n in (2, 3, 4)]
    forged = await _deliver(client, "d-5", secret="not-the-secret")  # noqa: S106
    assert (answered, queries) == ([HTTPStatus.ACCEPTED] * 3, [])
    assert forged.status_code == HTTPStatus.UNAUTHORIZED

    now = READ_AGAIN.total_seconds()
    async with app.state.sessions() as session:
        await session.execute(update(Project).values(paused=False))
        await session.commit()
    await _deliver(client, "d-6")
    async with app.state.sessions() as session:
        assert list(await session.scalars(select(WebhookDelivery.id))) == ["d-6"]


async def test_a_repository_another_project_uses_still_has_its_deliveries_handled(
    app: FastAPI, client: AsyncClient
) -> None:
    await _pause(app)
    async with app.state.sessions() as session:
        session.add(Project(name="other", home_repo="acme/other", base_repo=REPO.upper()))
        await session.commit()

    await _deliver(client, "d-1")

    async with app.state.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(WebhookDelivery)) == 1


async def test_a_runner_is_not_given_a_quiet_project_until_it_wakes(app: FastAPI, client: AsyncClient) -> None:
    async with app.state.sessions() as session:
        token = (await pool_tokens.create(session, f"{PROJECT}/local", "pc")).token
    headers = {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": "pc"}

    async def listed(**params: bool) -> list[str]:
        response = await client.get("/api/v1/runner/projects", headers=headers, params=params)
        return [p["name"] for p in response.json()]

    await _pause(app)
    assert (await listed(), await listed(include_quiet=True)) == ([], [PROJECT])  # a machine joining checks its token
    assert (await client.get(f"/api/v1/projects/{PROJECT}")).json()["quiet"] is True

    await add_run(client, 1, KEY, project=PROJECT, status="running")
    assert await listed() == [PROJECT]
    assert (await client.get(f"/api/v1/projects/{PROJECT}")).json()["quiet"] is False

    async with app.state.sessions() as session:  # it ends: its workflow still has its end to report and to clean up
        await session.execute(update(Run).values(status="finished", outcome="succeeded", ended_at=utcnow()))
        await session.commit()
    assert (await client.get(f"/api/v1/projects/{PROJECT}")).json()["quiet"] is True
    assert await listed() == [PROJECT]

    async with app.state.sessions() as session:
        await session.execute(update(Run).values(ended_at=utcnow() - LEAVE_OUT_AFTER))
        await session.commit()
    assert await listed() == []


async def test_opening_a_quiet_project_catches_it_up_once_in_a_few_minutes(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub
) -> None:
    github.add(1, "fact:ready", "type:bug")
    await _pass(app, github)
    assert (await client.post(CATCH_UP)).json() == {"started": False}  # not quiet: the sync's
    await _pause(app)
    github.issues[1].state = "closed"
    github._touch(1)  # noqa: SLF001 - GitHub's own `updated_at`
    await changed_since(app)

    assert (await client.post(CATCH_UP)).json() == {"started": True}
    assert await _state(app) == "closed"

    github.requests.clear()
    assert (await client.post(CATCH_UP)).json() == {"started": False}
    assert github.requests == []

    async with app.state.sessions() as session:  # a few minutes later
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        project.caught_up_at -= timedelta(minutes=5)
        await session.commit()
    assert (await client.post(CATCH_UP)).json() == {"started": True}


async def test_an_issue_of_a_quiet_projects_repository_another_projects_task_waits_on_is_still_read(
    app: FastAPI, github: MirrorGitHub
) -> None:
    github.add(1, "fact:ready", "type:bug")
    await _pass(app, github)
    await _pause(app)
    async with app.state.sessions() as session:
        session.add(Project(name="other", home_repo="acme/other", task_repo="acme/other"))  # its pass reads the issue
        waiting = MirroredTask(key="gh:acme/other#9", repo="acme/other", project="other", state="open", labels=[])
        waiting.links, waiting.depends_on = [], [KEY]
        session.add(waiting)
        await session.commit()
    github.issues[1].state = "closed"

    await _pass(app, github)

    assert await _state(app) == "closed"
