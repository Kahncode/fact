"""What an item waiting on a person needs: its gate's `human_need`, or a held task's from what held it."""

from datetime import UTC, datetime
from http import HTTPStatus
from typing import Any

from httpx import AsyncClient

T0 = datetime(2026, 1, 1, tzinfo=UTC)
RUN = {"project": "fact", "task_key": "gh:o/r#12", "workflow_type": "standard"}


async def _run(client: AsyncClient, workflow_id: str = "wf-1") -> str:
    response = await client.post("/api/v1/run-records", json={**RUN, "workflow_id": workflow_id})
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()["id"]


async def _gate(client: AsyncClient, run_id: str, gate_id: str, details: dict[str, Any]) -> None:
    """Open a gate as the worker records it: its step waiting, its details in its outputs, then its inbox item."""
    step = {"stage_id": "needs_human", "executor": "gate", "attempt": 1, "queued_at": T0.isoformat()}
    created = await client.post(f"/api/v1/runs/{run_id}/steps", json=step)
    assert created.status_code == HTTPStatus.CREATED, created.text
    outputs = {"gate_id": gate_id, "stage": "needs_human", "details": details}
    await client.patch(f"/api/v1/steps/{created.json()['id']}", json={"status": "waiting", "outputs": outputs})
    await _notify(client, run_id=run_id, notification_type="gate_waiting", dedupe_key=f"{run_id}:gate:{gate_id}")


async def _notify(client: AsyncClient, **body: str) -> None:
    response = await client.post("/api/v1/notifications", json={"title": "t", **body})
    assert response.status_code == HTTPStatus.CREATED, response.text


async def _listed(client: AsyncClient) -> dict[str, str | None]:
    items = (await client.get("/api/v1/notifications", params={"project": "fact"})).json()["items"]
    return {item["dedupe_key"]: item["human_need"] for item in items}


async def test_a_gate_needs_what_its_agent_asked(client: AsyncClient) -> None:
    acts, asks, review = await _run(client, "wf-1"), await _run(client, "wf-2"), await _run(client, "wf-3")
    await _gate(client, acts, "needs_human-1", {"human_need": "action", "action": "Add the secret."})
    await _gate(client, asks, "needs_human-1", {"human_need": "instruction", "question": "Which one?"})
    await _gate(client, review, "review-1", {"summary": "Review the config."})
    named = {"summary": "Deploy?", "approve_label": "Deploy", "decline_label": "Not now"}
    release, checks = await _run(client, "wf-4"), await _run(client, "wf-5")
    await _gate(client, release, "needs_human-1", named)
    await _gate(client, checks, "needs_human-1", {"human_need": "retry"})

    assert await _listed(client) == {
        f"{acts}:gate:needs_human-1": "action",
        f"{asks}:gate:needs_human-1": "instruction",
        f"{review}:gate:review-1": None,
        f"{release}:gate:needs_human-1": None,
        f"{checks}:gate:needs_human-1": "retry",
    }
    needs = (await client.get(f"/api/v1/runs/{acts}")).json()["needs"]
    assert (needs["gate_id"], needs["human_need"]) == ("needs_human-1", "action")
    needs = (await client.get(f"/api/v1/runs/{release}")).json()["needs"]
    assert (needs["approve_label"], needs["decline_label"]) == ("Deploy", "Not now")
    items = (await client.get("/api/v1/notifications", params={"project": "fact"})).json()["items"]
    assert {i["approve_label"] for i in items} == {None, "Deploy"}


async def test_a_questions_options_come_with_its_need(client: AsyncClient) -> None:
    asks, choice = await _run(client, "wf-1"), await _run(client, "wf-2")
    options = [
        {"label": "v1", "meaning": "What clients call today.", "recommended": False},
        {"label": "v2", "meaning": "The new one.", "recommended": True},
    ]
    question = {"human_need": "instruction", "question": "Which one?", "options": options}
    await _gate(client, asks, "needs_human-1", question)
    await _gate(client, choice, "review-1", {"summary": "Deploy?", "options": ["its own", "data"]})  # a project's gate

    assert (await client.get(f"/api/v1/runs/{asks}")).json()["needs"]["options"] == options
    items = (await client.get("/api/v1/notifications", params={"project": "fact"})).json()["items"]
    assert {i["run_id"]: i["options"] for i in items} == {asks: options, choice: None}


async def test_a_held_task_needs_an_action_unless_a_run_held_it(client: AsyncClient) -> None:
    run_id = await _run(client)
    await _notify(client, run_id=run_id, notification_type="task_held", dedupe_key=f"{run_id}:held")
    await _notify(
        client, project="fact", task_key="gh:o/r#3", notification_type="task_held", dedupe_key="held:gh:o/r#3"
    )
    await _notify(client, run_id=run_id, notification_type="prs_ready", dedupe_key=f"{run_id}:prs_ready")

    assert await _listed(client) == {
        f"{run_id}:held": "instruction",
        "held:gh:o/r#3": "action",
        f"{run_id}:prs_ready": None,
    }
