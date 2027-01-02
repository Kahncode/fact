"""
A finished run's open change set is read again, so its end is recorded, by webhook or by the task sync.

At once on a `pull_request` `closed` webhook (`fact.api.webhooks.change_set_ends`), and by the task sync's pull requests
phase, the backstop.
"""

import json
from collections.abc import Iterator
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api.auth.webhook import signature
from fact.api.event_topics import HOME, ChangeEvent, ChangeType, Subscription, Topic
from fact.api.internal_tasks import create_internal_task
from fact.api.mirror.store import find
from fact.api.sync.budget import Deadline
from fact.core.github import app as github_app
from fact.core.models import Notification, RunOutputRow
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from issues_env import BOT, write_issues_config
from mirror_github import REPO, FakeApp, MirrorGitHub
from pass_env import sync_pass
from sqlalchemy import update

RUN = {"workflow_id": "wf-1", "project": "issues", "task_key": "gh:acme/app#1", "workflow_type": "standard"}
SECRET = "webhook-secret-for-tests"  # noqa: S105


@pytest.fixture
def github() -> MirrorGitHub:
    return MirrorGitHub(pulls={5: "open", 6: "open"})


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, github: MirrorGitHub) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    monkeypatch.setenv("FACT_GITHUB_WEBHOOKS", "true")
    monkeypatch.setenv("FACT_GITHUB_WEBHOOK_SECRET", SECRET)
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: FakeApp(github))
    reset_settings()
    yield Settings()
    reset_settings()


async def _ended_with_prs_open(
    client: AsyncClient, *numbers: int, outcome: str = "succeeded", run: dict[str, str] = RUN
) -> str:
    """Record a run that ended with its change set open; one that `succeeded` sent its `prs_ready`, any other not."""
    run_id = (await client.post("/api/v1/run-records", json=run)).json()["id"]
    prs = [{"repo": "acme/app", "number": n, "url": f"https://github.test/pr/{n}", "head_sha": "abc"} for n in numbers]
    output = {"output_type": "change_set", "state": "open", "data": {"prs": prs}}
    assert (await client.put(f"/api/v1/runs/{run_id}/outputs/change_set", json=output)).status_code == HTTPStatus.OK
    note = {
        "run_id": run_id,
        "notification_type": "prs_ready" if outcome == "succeeded" else "run_failed",
        "title": "PRs ready" if outcome == "succeeded" else "Run failed",
        "dedupe_key": f"{run_id}:{'prs_ready' if outcome == 'succeeded' else outcome}",
    }
    assert (await client.post("/api/v1/notifications", json=note)).status_code == HTTPStatus.CREATED
    await client.patch(f"/api/v1/runs/{run_id}", json={"status": "finished", "outcome": outcome})
    return run_id


async def _sync(app: FastAPI, github: MirrorGitHub) -> None:
    await sync_pass(app.state.settings, app.state.sessions, FakeApp(github), Deadline(60))


async def _closed_webhook(app: FastAPI, number: int) -> None:
    """Deliver GitHub's `pull_request` `closed` for PR `number`, as GitHub signs it."""
    payload = {"action": "closed", "repository": {"full_name": REPO}, "pull_request": {"number": number}}
    body = json.dumps(payload).encode()
    headers = {
        "X-GitHub-Event": "pull_request",
        "X-GitHub-Delivery": f"d-{number}",
        "X-Hub-Signature-256": signature(SECRET, body),
        "Content-Type": "application/json",
    }
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as github_client:
        response = await github_client.post("/api/v1/github/webhook", content=body, headers=headers)
    assert response.status_code == HTTPStatus.ACCEPTED, response.text


async def _state(client: AsyncClient, run_id: str) -> tuple[str, int]:
    """Return the change set's state and how many of the run's notifications are left in the inbox."""
    outputs = (await client.get(f"/api/v1/runs/{run_id}")).json()["outputs"]
    items = (await client.get("/api/v1/notifications")).json()["items"]
    return outputs[0]["state"], len([n for n in items if n["run_id"] == run_id])


def _run_hints(subscription: Subscription) -> list[ChangeEvent]:
    """Take the run hints published since the last call."""
    seen = []
    while not subscription.queue.empty():
        change = subscription.queue.get_nowait()
        if change is not None and change.type == ChangeType.RUN:
            seen.append(change)
    return seen


@pytest.mark.parametrize("via", ["sync", "webhook"])
@pytest.mark.parametrize("ended", ["merged", "closed"])
async def test_prs_ready_resolves_once_every_pr_ended_on_github(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub, *, ended: str, via: str
) -> None:
    github.pulls[5] = "merged"
    run_id = await _ended_with_prs_open(client, 5, 6)
    hints = app.state.broker.subscribe([Topic(topic_type=HOME)])

    await (_closed_webhook(app, 5) if via == "webhook" else _sync(app, github))
    assert await _state(client, run_id) == ("open", 1)  # one PR still open
    assert _run_hints(hints) == []

    github.pulls[6] = ended
    await (_closed_webhook(app, 6) if via == "webhook" else _sync(app, github))
    assert await _state(client, run_id) == (ended, 0)
    merge_review = (await client.get(f"/api/v1/runs/{run_id}")).json()["outputs"][0]["data"].get("merge_review")
    assert merge_review == ("human_review" if ended == "merged" else None)  # a person merged it, outside the run
    assert _run_hints(hints) == [ChangeEvent(type=ChangeType.RUN, id=run_id, project=RUN["project"], run=run_id)]

    await (_closed_webhook(app, 5) if via == "webhook" else _sync(app, github))
    assert _run_hints(hints) == []  # recorded ended already


@pytest.mark.parametrize("via", ["sync", "webhook"])
async def test_a_change_set_naming_another_projects_repository_is_never_read(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub, *, via: str
) -> None:
    run_id = await _ended_with_prs_open(client, 5)
    foreign = {"prs": [{"repo": REPO, "number": 5}, {"repo": "other/app", "number": 6}]}
    async with app.state.sessions() as session:  # as a row stored before the API refused it
        await session.execute(update(RunOutputRow).where(RunOutputRow.run_id == run_id).values(data=foreign))
        await session.commit()
    github.pulls = {5: "merged", 6: "merged"}

    await (_closed_webhook(app, 5) if via == "webhook" else _sync(app, github))

    assert await _state(client, run_id) == ("open", 1)
    assert not [path for _, path, _ in github.requests if "/pulls/" in path]


async def _merge_review(client: AsyncClient, run_id: str) -> tuple[str, str | None]:
    output = (await client.get(f"/api/v1/runs/{run_id}")).json()["outputs"][0]
    return output["state"], output["data"].get("merge_review")


async def _merged_by_a_later_run(client: AsyncClient, number: int, merge_review: str) -> None:
    """Record a later run of the same task that reused PR `number` and merged it, recording how."""
    run_id = (await client.post("/api/v1/run-records", json={**RUN, "workflow_id": "wf-2"})).json()["id"]
    pr = {"repo": "acme/app", "number": number, "url": f"https://github.test/pr/{number}", "head_sha": "def"}
    output = {"output_type": "change_set", "state": "merged", "data": {"prs": [pr], "merge_review": merge_review}}
    assert (await client.put(f"/api/v1/runs/{run_id}/outputs/change_set", json=output)).status_code == HTTPStatus.OK
    await client.patch(f"/api/v1/runs/{run_id}", json={"status": "finished", "outcome": "succeeded"})


@pytest.mark.parametrize("merge_review", ["auto_merged", "human_review"])
async def test_a_pr_a_later_run_merged_is_recorded_as_that_run_recorded_it(
    app: FastAPI, client: AsyncClient, *, merge_review: str
) -> None:
    github = MirrorGitHub(pulls={5: "merged"}, merged_by={5: {"login": f"{BOT}[bot]", "type": "Bot"}})
    stopped = await _ended_with_prs_open(client, 5, outcome="stopped")
    await _merged_by_a_later_run(client, 5, merge_review)

    await _sync(app, github)

    assert await _merge_review(client, stopped) == ("merged", merge_review)


async def test_a_pr_the_app_merged_waits_for_the_run_that_merged_it_to_record_it(
    app: FastAPI, client: AsyncClient
) -> None:
    github = MirrorGitHub(pulls={5: "merged"}, merged_by={5: {"login": f"{BOT}[bot]", "type": "Bot"}})
    stopped = await _ended_with_prs_open(client, 5, outcome="stopped")

    await _sync(app, github)
    assert await _merge_review(client, stopped) == ("open", None)  # not a person's merge: left for a later pass

    await _merged_by_a_later_run(client, 5, "auto_merged")
    await _sync(app, github)
    assert await _merge_review(client, stopped) == ("merged", "auto_merged")


async def test_a_change_set_recorded_ended_is_not_read_again_and_its_prs_ready_stays_resolved(
    app: FastAPI, client: AsyncClient
) -> None:
    github = MirrorGitHub(pulls={5: "merged"})
    run_id = await _ended_with_prs_open(client, 5)
    await _sync(app, github)
    note = (await client.get("/api/v1/notifications", params={"resolved": "all"})).json()["items"][0]
    async with app.state.sessions() as session:  # back in the inbox, as no route puts it
        await session.execute(update(Notification).where(Notification.id == note["id"]).values(resolved_at=None))
        await session.commit()
    github.requests.clear()

    await _sync(app, github)

    assert await _state(client, run_id) == ("merged", 0)  # the sweep reads the state: a reopened one does not stay
    assert not github.paths("GET", "/repos/acme/app/pulls/5")  # not read again


@pytest.mark.parametrize("outcome", ["needs_human", "failed"])
@pytest.mark.parametrize("ended", ["merged", "closed"])
async def test_a_run_that_ended_before_asking_for_review_has_its_change_set_end_recorded(
    app: FastAPI, client: AsyncClient, *, outcome: str, ended: str
) -> None:
    github = MirrorGitHub(pulls={5: "open"})
    run_id = await _ended_with_prs_open(client, 5, outcome=outcome)

    await _sync(app, github)
    assert await _state(client, run_id) == ("open", 1)  # still open: read again next pass

    github.pulls[5] = ended
    github.requests.clear()
    await _sync(app, github)
    assert github.paths("GET", "/repos/acme/app/pulls/5")
    assert await _state(client, run_id) == (ended, 1)  # its `run_failed` is not the change set's to resolve

    github.requests.clear()
    await _sync(app, github)
    assert not github.paths("GET", "/repos/acme/app/pulls/5")  # recorded ended: not read again


@pytest.mark.parametrize(
    ("name", "planned", "ended", "reason"),
    [
        ("plan-1", False, "merged", "completed"),  # the project's chat, its `.fact/` change alone
        ("plan-1", False, "closed", "dropped"),
        ("plan-1", True, "closed", "completed"),  # with a plan, which was written
    ],
)
async def test_a_chats_session_task_closes_once_its_pr_merged_or_closed_without_a_sync_pass(  # noqa: PLR0913 - its end
    app: FastAPI, client: AsyncClient, github: MirrorGitHub, *, name: str, planned: bool, ended: str, reason: str
) -> None:
    key = f"fact:issues/{name}"
    async with app.state.sessions() as session:
        await create_internal_task(session, "issues", name, title="Edit", body="", work_type="chore")
    edit = {"workflow_id": "wf-edit", "project": "issues", "task_key": key, "workflow_type": "edit"}
    run_id = await _ended_with_prs_open(client, 5, run=edit)
    if planned:
        async with app.state.sessions() as session, session.begin():
            session.add(RunOutputRow(run_id=run_id, key="tasks", output_type="tasks", data={"created": {}}))
    await _sync(app, github)  # its PR open: the task stays open

    github.pulls[5] = ended
    await _closed_webhook(app, 5)

    async with app.state.sessions() as session:
        row = await find(session, key)
        assert row is not None
        assert (row.state, row.close_reason) == ("closed", reason)
    assert await _state(client, run_id) == (ended, 0)
    github.requests.clear()
    await _sync(app, github)  # the backstop: recorded already, nothing to read or change
    assert not github.paths("GET", "/repos/acme/app/pulls/5")
    assert await _state(client, run_id) == (ended, 0)
