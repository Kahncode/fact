# ruff: noqa: F811 - fixtures imported from webhook_env by name
"""
`POST /api/v1/github/webhook`: a signed delivery, stored once, refreshes the mirror and starts work, or wakes a run.

Against the fake GitHub of the mirror tests; Temporal is a fake recording the starts and the signals.
"""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus

from fact.api.sync.daily import run_daily
from fact.core.gates import GITHUB_EVENT, GitHubEvent
from fact.core.webhook_models import WebhookDelivery
from fastapi import FastAPI
from httpx import AsyncClient
from issues_env import PROJECT
from mirror_github import REPO, MirrorGitHub
from sqlalchemy import select
from webhook_env import SignalTemporal, deliver, github, github_client, issue, settings, temporal  # noqa: F401 - fixtures

FORGED = "not-the-secret"
READY = "fact:ready"


async def test_a_bad_signature_is_refused_and_a_repeated_delivery_does_nothing(
    github_client: AsyncClient, github: MirrorGitHub, temporal: SignalTemporal
) -> None:
    github.add(1, READY, "type:bug")
    labeled = {"action": "labeled", "issue": issue(1), "label": {"name": READY}}

    forged = await deliver(github_client, "issues", "d-1", labeled, secret=FORGED)
    assert forged.status_code == HTTPStatus.UNAUTHORIZED
    assert github.requests == []

    first = await deliver(github_client, "issues", "d-1", labeled)
    assert (first.status_code, first.json()["duplicate"]) == (HTTPStatus.ACCEPTED, False)
    read, started = len(github.requests), list(temporal.started)

    again = await deliver(github_client, "issues", "d-1", labeled)
    assert (again.status_code, again.json()["duplicate"]) == (HTTPStatus.ACCEPTED, True)
    assert (len(github.requests), temporal.started) == (read, started)


async def test_deliveries_are_refused_while_webhooks_are_off(app: FastAPI, github_client: AsyncClient) -> None:
    app.state.settings = app.state.settings.model_copy(update={"github_webhooks": False})
    response = await deliver(github_client, "issues", "d-1", {"action": "opened", "issue": issue(1)})
    assert response.status_code == HTTPStatus.UNAUTHORIZED


async def _open_run_on_pr(
    client: AsyncClient, n: int, status: str, output: str = "change_set", prs: object = None
) -> None:
    """Record an open run whose `output` holds the PR: its change set, or a planning commit's action (`fact.core.action_steps`)."""
    body = {"workflow_id": f"run-{n}", "project": PROJECT, "task_key": f"gh:{REPO}#{n}", "workflow_type": "standard"}
    run = (await client.post("/api/v1/run-records", json=body)).json()
    data = {"prs": [PR] if prs is None else prs}
    await client.put(f"/api/v1/runs/{run['id']}/outputs/{output}", json={"output_type": output, "data": data})
    await client.patch(f"/api/v1/runs/{run['id']}", json={"status": status})


PR = {"repo": REPO, "number": 40, "url": f"https://github.test/{REPO}/pull/40", "head_sha": "abc"}
REVIEW = {"action": "submitted", "pull_request": {"number": 40}, "review": {"id": 9, "state": "approved"}}


async def test_a_review_wakes_the_open_run_whose_change_set_holds_the_pr(
    client: AsyncClient, github_client: AsyncClient, temporal: SignalTemporal
) -> None:
    for n, status in [(1, "waiting"), (2, "finished")]:
        await _open_run_on_pr(client, n, status)

    await deliver(github_client, "pull_request_review", "d-1", REVIEW)

    expected = GitHubEvent(repo=REPO, number=40, event="pull_request_review")
    assert temporal.signals == [("run-1", GITHUB_EVENT, expected)]


async def test_a_run_with_a_malformed_change_set_does_not_stop_another_from_waking(
    client: AsyncClient, github_client: AsyncClient, temporal: SignalTemporal
) -> None:
    await _open_run_on_pr(client, 1, "waiting", prs=["not a PR", {"repo": REPO, "number": "forty"}])
    await _open_run_on_pr(client, 2, "waiting")

    await deliver(github_client, "pull_request_review", "d-1", REVIEW)

    assert [workflow_id for workflow_id, _, _ in temporal.signals] == ["run-2"]


async def test_a_check_suite_done_wakes_the_planning_run_waiting_for_its_plans_pr_to_merge(
    client: AsyncClient, github_client: AsyncClient, temporal: SignalTemporal
) -> None:
    await _open_run_on_pr(client, 1, "waiting", output="action")
    suite = {"action": "completed", "check_suite": {"pull_requests": [{"number": 40}]}}

    await deliver(github_client, "check_suite", "d-1", suite)

    assert temporal.signals == [("run-1", GITHUB_EVENT, GitHubEvent(repo=REPO, number=40, event="check_suite"))]


async def test_a_push_to_the_pr_wakes_its_run_and_an_edit_does_not(
    client: AsyncClient, github_client: AsyncClient, temporal: SignalTemporal
) -> None:
    await _open_run_on_pr(client, 1, "waiting")

    await deliver(github_client, "pull_request", "d-1", {"action": "edited", "pull_request": {"number": 40}})
    await deliver(github_client, "pull_request", "d-2", {"action": "synchronize", "pull_request": {"number": 40}})

    expected = GitHubEvent(repo=REPO, number=40, event="pull_request")
    assert temporal.signals == [("run-1", GITHUB_EVENT, expected)]


async def test_a_redelivery_of_a_delivery_whose_handling_failed_is_handled(
    client: AsyncClient, github_client: AsyncClient, temporal: SignalTemporal
) -> None:
    await _open_run_on_pr(client, 1, "waiting")
    temporal.down = True
    await deliver(github_client, "pull_request_review", "d-1", REVIEW)
    assert temporal.signals == []

    temporal.down = False
    again = await deliver(github_client, "pull_request_review", "d-1", REVIEW)  # GitHub's Redeliver: the same id

    assert again.json()["duplicate"] is False
    expected = GitHubEvent(repo=REPO, number=40, event="pull_request_review")
    assert temporal.signals == [("run-1", GITHUB_EVENT, expected)]


async def test_the_sync_prunes_the_deliveries_older_than_their_retention_once_a_day(app: FastAPI) -> None:
    now = datetime.now(UTC)
    async with app.state.sessions() as session:
        session.add(WebhookDelivery(id="old", event="issues", received_at=now - timedelta(days=31)))
        session.add(WebhookDelivery(id="recent", event="issues", received_at=now - timedelta(days=29)))
        await session.commit()

    assert await run_daily(app.state, now) == timedelta(days=1)
    async with app.state.sessions() as session:
        assert (await session.scalars(select(WebhookDelivery.id))).all() == ["recent"]

    hour, day = now + timedelta(hours=1), now + timedelta(days=2)
    assert await run_daily(app.state, hour) == timedelta(hours=23)  # after a restart too: not again
    await run_daily(app.state, day)
    async with app.state.sessions() as session:
        assert (await session.scalars(select(WebhookDelivery.id))).all() == []
