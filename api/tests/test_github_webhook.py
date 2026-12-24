"""
`POST /api/v1/github/webhook`: a signed delivery, stored once, refreshes the mirror and starts work, or wakes a run.

Against the fake GitHub of the mirror tests; Temporal is a fake recording the starts and the signals.
"""

import asyncio
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest
from fact.api.auth.webhook import signature
from fact.api.mirror import hydrate, store
from fact.api.sync.daily import run_daily
from fact.api.webhooks import issues
from fact.core.gates import GITHUB_EVENT, GitHubEvent
from fact.core.github import app as github_app
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.webhook_models import WebhookDelivery
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from issues_env import PROJECT, write_issues_config
from mirror_github import REPO, FakeApp, MirrorGitHub
from mirror_rows import load
from scheduler_env import FakeTemporal, connect_runner
from sqlalchemy import select

SECRET = "webhook-secret-for-tests"  # noqa: S105
FORGED = "not-the-secret"
READY = "fact:ready"
URL = "/api/v1/github/webhook"
REPOSITORY = {"full_name": REPO}


class SignalTemporal(FakeTemporal):
    """Also records each signal sent: (workflow id, signal name, argument)."""

    def __init__(self) -> None:
        super().__init__()
        self.signals: list[tuple[str, str, object]] = []
        self.down = False  # True: each signal fails, as when Temporal is unreachable

    def get_workflow_handle(self, workflow_id: str) -> _Handle:
        return _Handle(self, workflow_id)


class _Handle:
    def __init__(self, temporal: SignalTemporal, workflow_id: str) -> None:
        self.temporal, self.workflow_id = temporal, workflow_id

    async def signal(self, name: str, arg: object) -> None:
        if self.temporal.down:
            msg = "Temporal is unreachable"
            raise RuntimeError(msg)
        self.temporal.signals.append((self.workflow_id, name, arg))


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


@pytest.fixture
async def temporal(app: FastAPI) -> SignalTemporal:
    app.state.temporal = SignalTemporal()
    await connect_runner(app.state, f"{PROJECT}/local")
    return app.state.temporal


@pytest.fixture
async def github_client(app: FastAPI) -> Iterator[AsyncClient]:
    """GitHub, which sends no token: only the signature."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


def _issue(n: int) -> dict[str, Any]:
    return {"number": n, "repository_url": f"https://api.github.test/repos/{REPO}"}


async def _deliver(
    http: AsyncClient, event: str, delivery: str, payload: dict[str, Any], *, secret: str = SECRET
) -> Any:  # noqa: ANN401
    body = json.dumps({"repository": REPOSITORY, **payload}).encode()
    headers = {
        "X-GitHub-Event": event,
        "X-GitHub-Delivery": delivery,
        "X-Hub-Signature-256": signature(secret, body),
        "Content-Type": "application/json",
    }
    return await http.post(URL, content=body, headers=headers)


async def test_a_bad_signature_is_refused_and_a_repeated_delivery_does_nothing(
    github_client: AsyncClient, github: MirrorGitHub, temporal: SignalTemporal
) -> None:
    github.add(1, READY, "type:bug")
    labeled = {"action": "labeled", "issue": _issue(1), "label": {"name": READY}}

    forged = await _deliver(github_client, "issues", "d-1", labeled, secret=FORGED)
    assert forged.status_code == HTTPStatus.UNAUTHORIZED
    assert github.requests == []

    first = await _deliver(github_client, "issues", "d-1", labeled)
    assert (first.status_code, first.json()["duplicate"]) == (HTTPStatus.ACCEPTED, False)
    read, started = len(github.requests), list(temporal.started)

    again = await _deliver(github_client, "issues", "d-1", labeled)
    assert (again.status_code, again.json()["duplicate"]) == (HTTPStatus.ACCEPTED, True)
    assert (len(github.requests), temporal.started) == (read, started)


async def test_deliveries_are_refused_while_webhooks_are_off(app: FastAPI, github_client: AsyncClient) -> None:
    app.state.settings = app.state.settings.model_copy(update={"github_webhooks": False})
    response = await _deliver(github_client, "issues", "d-1", {"action": "opened", "issue": _issue(1)})
    assert response.status_code == HTTPStatus.UNAUTHORIZED


async def test_labelling_an_issue_ready_mirrors_it_and_starts_it_without_a_sync_pass(
    app: FastAPI, github_client: AsyncClient, github: MirrorGitHub, temporal: SignalTemporal
) -> None:
    github.add(1, READY, "type:bug")

    await _deliver(github_client, "issues", "d-1", {"action": "labeled", "issue": _issue(1), "label": {"name": READY}})

    async with app.state.sessions() as session:
        row = await store.find(session, "gh:acme/app#1")
    assert row is not None
    assert (row.project, READY in row.labels) == (PROJECT, True)
    assert temporal.started == ["run-gh-acme-app-1-1"]


async def test_a_sub_issues_delivery_updates_both_issues_relations(
    app: FastAPI, github_client: AsyncClient, github: MirrorGitHub, temporal: SignalTemporal
) -> None:
    github.add(5, "fact:planned")
    github.add(6, READY)
    await _deliver(github_client, "issues", "d-1", {"action": "opened", "issue": _issue(5)})
    github.issues[6].parent = 5

    payload = {"action": "sub_issue_added", "parent_issue": _issue(5), "sub_issue": _issue(6)}
    await _deliver(github_client, "sub_issues", "d-2", payload)

    async with app.state.sessions() as session:
        rows = await load(session)
    parent, child = rows["gh:acme/app#5"], rows["gh:acme/app#6"]
    assert (parent.sub_issues, child.parent) == (["gh:acme/app#6"], "gh:acme/app#5")
    assert temporal.started == []  # its parent is not ready


async def _open_run_on_pr(client: AsyncClient, n: int, status: str, output: str = "change_set") -> None:
    """Record an open run whose `output` holds the PR: its change set, or a planning commit's action (`fact.core.action_steps`)."""
    body = {"workflow_id": f"run-{n}", "project": PROJECT, "task_key": f"gh:{REPO}#{n}", "workflow_type": "standard"}
    run = (await client.post("/api/v1/run-records", json=body)).json()
    await client.put(f"/api/v1/runs/{run['id']}/outputs/{output}", json={"output_type": output, "data": {"prs": [PR]}})
    await client.patch(f"/api/v1/runs/{run['id']}", json={"status": status})


PR = {"repo": REPO, "number": 40, "url": f"https://github.test/{REPO}/pull/40", "head_sha": "abc"}
REVIEW = {"action": "submitted", "pull_request": {"number": 40}, "review": {"id": 9, "state": "approved"}}


async def test_a_review_wakes_the_open_run_whose_change_set_holds_the_pr(
    client: AsyncClient, github_client: AsyncClient, temporal: SignalTemporal
) -> None:
    for n, status in [(1, "waiting"), (2, "finished")]:
        await _open_run_on_pr(client, n, status)

    await _deliver(github_client, "pull_request_review", "d-1", REVIEW)

    expected = GitHubEvent(repo=REPO, number=40, event="pull_request_review")
    assert temporal.signals == [("run-1", GITHUB_EVENT, expected)]


async def test_a_check_suite_done_wakes_the_planning_run_waiting_for_its_plans_pr_to_merge(
    client: AsyncClient, github_client: AsyncClient, temporal: SignalTemporal
) -> None:
    await _open_run_on_pr(client, 1, "waiting", output="action")
    suite = {"action": "completed", "check_suite": {"pull_requests": [{"number": 40}]}}

    await _deliver(github_client, "check_suite", "d-1", suite)

    assert temporal.signals == [("run-1", GITHUB_EVENT, GitHubEvent(repo=REPO, number=40, event="check_suite"))]


async def test_a_push_to_the_pr_wakes_its_run_and_an_edit_does_not(
    client: AsyncClient, github_client: AsyncClient, temporal: SignalTemporal
) -> None:
    await _open_run_on_pr(client, 1, "waiting")

    await _deliver(github_client, "pull_request", "d-1", {"action": "edited", "pull_request": {"number": 40}})
    await _deliver(github_client, "pull_request", "d-2", {"action": "synchronize", "pull_request": {"number": 40}})

    expected = GitHubEvent(repo=REPO, number=40, event="pull_request")
    assert temporal.signals == [("run-1", GITHUB_EVENT, expected)]


async def test_a_redelivery_of_a_delivery_whose_handling_failed_is_handled(
    client: AsyncClient, github_client: AsyncClient, temporal: SignalTemporal
) -> None:
    await _open_run_on_pr(client, 1, "waiting")
    temporal.down = True
    await _deliver(github_client, "pull_request_review", "d-1", REVIEW)
    assert temporal.signals == []

    temporal.down = False
    again = await _deliver(github_client, "pull_request_review", "d-1", REVIEW)  # GitHub's Redeliver: the same id

    assert again.json()["duplicate"] is False
    expected = GitHubEvent(repo=REPO, number=40, event="pull_request_review")
    assert temporal.signals == [("run-1", GITHUB_EVENT, expected)]


async def test_the_sync_prunes_the_deliveries_older_than_their_retention_once_a_day(app: FastAPI) -> None:
    now = datetime.now(UTC)
    async with app.state.sessions() as session:
        session.add(WebhookDelivery(id="old", event="issues", received_at=now - timedelta(days=31)))
        session.add(WebhookDelivery(id="recent", event="issues", received_at=now - timedelta(days=29)))
        await session.commit()

    assert await run_daily(app.state.sessions, now) == timedelta(days=1)
    async with app.state.sessions() as session:
        assert (await session.scalars(select(WebhookDelivery.id))).all() == ["recent"]

    hour, day = now + timedelta(hours=1), now + timedelta(days=2)
    assert await run_daily(app.state.sessions, hour) == timedelta(hours=23)  # after a restart too: not again
    await run_daily(app.state.sessions, day)
    async with app.state.sessions() as session:
        assert (await session.scalars(select(WebhookDelivery.id))).all() == []


async def test_a_burst_of_issue_deliveries_holds_one_database_connection(
    app: FastAPI,
    github_client: AsyncClient,
    github: MirrorGitHub,
    temporal: SignalTemporal,  # noqa: ARG001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: a bulk edit's deliveries, each reading GitHub with a connection open, left none for the UI."""
    numbers = range(1, 9)
    for n in numbers:
        github.add(n, "fact:planned")
    reading, most, waiting = 0, 0, asyncio.Event()
    received = 0
    read_one = hydrate.read_one

    async def slow_read(client: AsyncClient, key: str) -> Any:  # noqa: ANN401
        nonlocal reading, most
        reading += 1
        most = max(most, reading)
        async with asyncio.timeout(10):
            await waiting.wait()  # GitHub answers only once every delivery is in
        await asyncio.sleep(0)
        reading -= 1
        return await read_one(client, key)

    refresh_issues = issues.refresh_issues

    async def counted(*args: Any) -> set[str]:  # noqa: ANN401
        nonlocal received
        received += 1
        if received == len(numbers):
            waiting.set()
        return await refresh_issues(*args)

    monkeypatch.setattr(hydrate, "read_one", slow_read)
    monkeypatch.setattr(issues, "refresh_issues", counted)

    await asyncio.gather(
        *(_deliver(github_client, "issues", f"d-{n}", {"action": "edited", "issue": _issue(n)}) for n in numbers)
    )

    assert most == 1
    async with app.state.sessions() as session:
        assert len(await store.find_many(session, [f"gh:{REPO}#{n}" for n in numbers])) == len(numbers)
