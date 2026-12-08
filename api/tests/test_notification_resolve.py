"""Notifications resolve on their own once what they asked for no longer applies, whoever caused the event."""

from http import HTTPStatus
from typing import Any

import pytest
from fact.core.models import Notification
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import update

RUN = {"workflow_id": "wf-1", "project": "fact", "task_key": "task:M2-03", "workflow_type": "standard"}


async def _run(client: AsyncClient) -> str:
    return (await client.post("/api/v1/run-records", json=RUN)).json()["id"]


async def _notify(client: AsyncClient, run_id: str, notification_type: str, key: str) -> int:
    body = {"run_id": run_id, "notification_type": notification_type, "title": key, "dedupe_key": f"{run_id}:{key}"}
    response = await client.post("/api/v1/notifications", json=body)
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()["id"]


async def _inbox(client: AsyncClient) -> set[str]:
    """Return the dedupe keys left in the inbox, without the run id."""
    return {n["dedupe_key"].split(":", 1)[1] for n in (await client.get("/api/v1/notifications")).json()["items"]}


async def _patch(client: AsyncClient, path: str, body: dict[str, Any]) -> None:
    response = await client.patch(f"/api/v1{path}", json=body)
    assert response.status_code == HTTPStatus.OK, response.text


async def _reopen(app: FastAPI, *ids: int) -> None:
    """Put resolved notifications back in the inbox, as no route does: what an event then does to them shows."""
    async with app.state.sessions() as session:
        await session.execute(update(Notification).where(Notification.id.in_(ids)).values(resolved_at=None))
        await session.commit()


async def test_an_answered_gate_resolves_its_own_notification(client: AsyncClient) -> None:
    run_id = await _run(client)
    await _notify(client, run_id, "gate_waiting", "gate:review-1")
    await _notify(client, run_id, "gate_waiting", "gate:review-2")
    step = {"stage_id": "review", "executor": "gate", "attempt": 1, "started_at": "2026-11-01T00:00:00Z"}
    step_id = (await client.post(f"/api/v1/runs/{run_id}/steps", json=step)).json()["id"]
    await _patch(client, f"/steps/{step_id}", {"status": "waiting", "outputs": {"gate_id": "review-1"}})
    assert await _inbox(client) == {"gate:review-1", "gate:review-2"}  # still open

    answered = {"status": "finished", "outcome": "passed", "outputs": {"gate_id": "review-1", "decision": "approve"}}
    await _patch(client, f"/steps/{step_id}", answered)

    assert await _inbox(client) == {"gate:review-2"}


async def test_prs_ready_resolves_once_the_change_set_merged_or_closed(client: AsyncClient) -> None:
    run_id = await _run(client)
    await _notify(client, run_id, "prs_ready", "prs_ready")
    for state, left in (("open", {"prs_ready"}), ("closed", set())):
        body = {"output_type": "change_set", "state": state, "data": {"prs": []}}
        assert (await client.put(f"/api/v1/runs/{run_id}/outputs/change_set", json=body)).status_code == HTTPStatus.OK
        assert await _inbox(client) == left


@pytest.mark.parametrize(
    ("event", "outcome", "left"),
    [
        ("approved", "passed", set()),
        ("changes_requested", "needs_human", set()),
        ("merged", "passed", set()),
        ("closed", "needs_human", set()),
        ("commented", "passed", {"prs_ready"}),  # a reply-only round: the PRs still wait for a review
    ],
)
async def test_a_review_wait_resolves_prs_ready_unless_only_a_comment_ended_it(
    client: AsyncClient, event: str, outcome: str, left: set[str]
) -> None:
    run_id = await _run(client)
    await _notify(client, run_id, "prs_ready", "prs_ready")
    step = {"stage_id": "wait_for_review", "executor": "gate", "attempt": 1, "started_at": "2026-11-01T00:00:00Z"}
    step_id = (await client.post(f"/api/v1/runs/{run_id}/steps", json=step)).json()["id"]

    outputs = {"gate_id": "wait_for_review-1", "details": {"review_event_types": [event]}}
    await _patch(client, f"/steps/{step_id}", {"status": "finished", "outcome": outcome, "outputs": outputs})

    assert await _inbox(client) == left


async def test_a_stopped_run_resolves_its_gates_and_failures(client: AsyncClient) -> None:
    run_id = await _run(client)
    for notification_type, key in (("run_failed", "run_failed"), ("gate_waiting", "gate:g-1")):
        await _notify(client, run_id, notification_type, key)
    await _notify(client, run_id, "task_held", "held")

    await _patch(client, f"/runs/{run_id}", {"status": "finished", "outcome": "stopped"})

    assert await _inbox(client) == {"held"}


async def test_a_failed_run_keeps_its_failure_in_the_inbox_until_read(client: AsyncClient) -> None:
    run_id = await _run(client)
    await _notify(client, run_id, "gate_waiting", "gate:g-1")
    await _notify(client, run_id, "run_failed", "run_failed")

    await _patch(client, f"/runs/{run_id}", {"status": "finished", "outcome": "needs_human"})

    assert await _inbox(client) == {"run_failed"}  # the gate no longer waits; the failure is not read yet


async def test_a_run_or_gate_recorded_finished_again_leaves_a_reopened_one_alone(
    app: FastAPI, client: AsyncClient
) -> None:
    run_id = await _run(client)
    gate = await _notify(client, run_id, "gate_waiting", "gate:g-1")
    failed = await _notify(client, run_id, "run_failed", "run_failed")
    step = {"stage_id": "review", "executor": "gate", "attempt": 1, "started_at": "2026-11-01T00:00:00Z"}
    step_id = (await client.post(f"/api/v1/runs/{run_id}/steps", json=step)).json()["id"]
    answered = {"status": "finished", "outcome": "passed", "outputs": {"gate_id": "g-1"}}
    await _patch(client, f"/steps/{step_id}", answered)
    await _patch(client, f"/runs/{run_id}", {"status": "finished", "outcome": "stopped"})
    await _reopen(app, gate, failed)

    await _patch(client, f"/steps/{step_id}", answered)  # an activity retry
    await _patch(client, f"/runs/{run_id}", {"status": "finished", "outcome": "stopped", "human_touches": 1})

    assert await _inbox(client) == {"gate:g-1", "run_failed"}


async def test_reading_resolves_only_what_informs(client: AsyncClient) -> None:
    run_id = await _run(client)
    read = [
        await _notify(client, run_id, notification_type, notification_type)
        for notification_type in ("run_finished", "run_failed", "task_held")
    ]

    for notification in read:
        assert (await client.post(f"/api/v1/notifications/{notification}/read")).status_code == HTTPStatus.OK

    assert await _inbox(client) == {"task_held"}  # read, it still asks a person


async def test_a_newer_refusal_resolves_the_older_ones_of_its_project_alone(client: AsyncClient) -> None:
    for key in ("version_refused:acme:1:", "version_refused:acme-two:1:", "version_refused:acme:2:"):
        body = {"notification_type": "error", "title": key, "dedupe_key": key}
        assert (await client.post("/api/v1/notifications", json=body)).status_code == HTTPStatus.CREATED

    left = {n["dedupe_key"] for n in (await client.get("/api/v1/notifications")).json()["items"]}
    assert left == {"version_refused:acme-two:1:", "version_refused:acme:2:"}
