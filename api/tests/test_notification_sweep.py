"""The task sync's sweep resolves, from state alone, what no longer asks for a person, and notifies every held task."""

import uuid
from datetime import UTC, datetime, timedelta
from http import HTTPStatus

from fact.api.held_notifications import notify_held_tasks
from fact.api.notification_sweep import resolve_stale
from fact.api.task_needs import task_needs
from fact.core.models import Notification, Step
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from httpx import AsyncClient
from pass_env import id_of

NOW = datetime(2026, 11, 29, tzinfo=UTC)


async def _run(client: AsyncClient, task_key: str, *, outcome: str | None = "failed") -> str:
    body = {
        "workflow_id": f"wf-{uuid.uuid4().hex}",
        "project": "fact",
        "task_key": task_key,
        "workflow_type": "standard",
    }
    run_id = (await client.post("/api/v1/run-records", json=body)).json()["id"]
    if outcome is not None:
        await client.patch(f"/api/v1/runs/{run_id}", json={"status": "finished", "outcome": outcome})
    return run_id


async def _notify(client: AsyncClient, run_id: str, notification_type: str) -> None:
    body = {
        "run_id": run_id,
        "notification_type": notification_type,
        "title": notification_type,
        "dedupe_key": f"{run_id}:{notification_type}",
    }
    assert (await client.post("/api/v1/notifications", json=body)).status_code == HTTPStatus.CREATED


def _task(key: str, state: str, *labels: str) -> MirroredTask:
    return MirroredTask(key=key, project="fact", title=f"Task {key}", state=state, labels=["fact:ready", *labels])


async def _inbox(client: AsyncClient) -> set[tuple[str | None, str]]:
    return {
        (n["task_key"], n["notification_type"]) for n in (await client.get("/api/v1/notifications")).json()["items"]
    }


async def test_the_sweep_resolves_what_no_longer_applies(client: AsyncClient, app: FastAPI) -> None:
    released, closed, held, live = "gh:o/r#1", "gh:o/r#2", "gh:o/r#3", "gh:o/r#4"
    for key in (released, closed, held):
        run_id = await _run(client, key)
        for notification_type in ("task_held", "run_failed", "gate_waiting"):
            await _notify(client, run_id, notification_type)
    merged = await _run(client, "gh:o/r#9", outcome="succeeded")
    output = {"output_type": "change_set", "state": "merged", "data": {"prs": []}}
    await client.put(f"/api/v1/runs/{merged}/outputs/change_set", json=output)
    async with app.state.sessions() as session:
        session.add_all([_task(released, "open"), _task(closed, "closed"), _task(held, "open", "fact:needs-human")])
        ready = Notification(
            project_id=await id_of(session, "fact"),
            run_id=merged,
            notification_type="prs_ready",
            title="ready",
            dedupe_key=f"{merged}:prs_ready",
        )
        session.add(ready)  # recorded before the change set's resolve rule existed
        await session.commit()
    running = await _run(client, live, outcome=None)
    await _notify(client, running, "gate_waiting")

    async with app.state.sessions() as session:
        await resolve_stale(session, await id_of(session, "fact"))
        await session.commit()

    assert await _inbox(client) == {
        (released, "run_failed"),  # the task is open and not held: the failure still asks
        (held, "task_held"),
        (held, "run_failed"),
        (held, "gate_waiting"),  # its run failed while it asked: the question still waits
        (live, "gate_waiting"),
    }


async def test_the_sweep_resolves_a_prs_ready_a_finished_review_wait_answered(
    client: AsyncClient, app: FastAPI
) -> None:
    run_id = await _run(client, "gh:o/r#8", outcome=None)
    async with app.state.sessions() as session:  # the step finished before its event resolved anything
        wait = Step(run_id=run_id, stage_id="wait_for_review", executor="gate", attempt=1, status="finished")
        wait.outputs = {"details": {"review_event_types": ["approved"]}}
        wait.ended_at = NOW
        fact = await id_of(session, "fact")
        answered = Notification(
            project_id=fact, run_id=run_id, notification_type="prs_ready", title="1", dedupe_key=f"{run_id}:prs_ready"
        )
        asked_again = Notification(
            project_id=fact, run_id=run_id, notification_type="prs_ready", title="2", dedupe_key=f"{run_id}:prs_ready:2"
        )
        answered.created_at, asked_again.created_at = NOW - timedelta(hours=1), NOW + timedelta(hours=1)
        session.add_all([wait, answered, asked_again])
        await session.commit()

    async with app.state.sessions() as session:
        await resolve_stale(session, await id_of(session, "fact"))
        await session.commit()

    assert [n["dedupe_key"] for n in (await client.get("/api/v1/notifications")).json()["items"]] == [
        f"{run_id}:prs_ready:2"
    ]


async def test_every_held_task_without_one_gets_its_task_held(client: AsyncClient, app: FastAPI) -> None:
    planned, held_by_fact, running, stopped = "gh:o/r#5", "gh:o/r#6", "gh:o/r#7", "gh:o/r#8"
    await _notify(client, await _run(client, held_by_fact, outcome="needs_human"), "task_held")
    await _run(client, running, outcome=None)
    await _run(client, stopped, outcome="stopped")  # a person stopped it: held, and no notification
    async with app.state.sessions() as session:
        needs = "fact:needs-human"
        session.add_all(
            [
                _task(planned, "open", needs),
                _task(held_by_fact, "open", needs),
                _task(running, "open", needs),
                _task(stopped, "open", needs),
            ]
        )
        await session.commit()

    async with app.state.sessions() as session:
        assert await notify_held_tasks(session, NOW, "fact") == [planned]
        assert await notify_held_tasks(session, NOW, "fact") == []  # once
        await session.commit()
        needs_of_planned = await task_needs(session, planned, [])

    assert needs_of_planned is not None
    assert (needs_of_planned.run_id, needs_of_planned.notification_type) == (None, "task_held")
    assert needs_of_planned.body == "Do what the task says, then choose Done."
