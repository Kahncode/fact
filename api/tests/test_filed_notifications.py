"""A `task_filed` stays in the inbox until its task is triaged: marked ready, run (Plan included) or closed."""

import uuid
from datetime import UTC, datetime
from http import HTTPStatus

import pytest
from fact.api.mirror.issue import Issue
from fact.api.mirror.repos import SyncedRepos
from fact.api.mirror_writes.save import save_issues
from fact.api.notification_resolve import run_created
from fact.api.notification_sweep import resolve_stale
from fact.core.models import Run
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from httpx import AsyncClient
from pass_env import id_of

NOW = datetime(2026, 12, 2, tzinfo=UTC)
FILED = "gh:o/r#7"
SYNCED = SyncedRepos({"o/r": ("o/r", "fact")})


async def _run(client: AsyncClient, task_key: str) -> str:
    body = {"workflow_id": f"wf-{uuid.uuid4().hex}", "project": "fact", "task_key": task_key, "workflow_type": "report"}
    return (await client.post("/api/v1/run-records", json=body)).json()["id"]


async def _file(client: AsyncClient) -> str:
    """Record what a `report` run's Apply sends for the task it filed; return the report's run id."""
    run_id = await _run(client, "fact:fact/security-review")
    body = {
        "run_id": run_id,
        "notification_type": "task_filed",
        "title": "fix(api): check the origin",
        "dedupe_key": f"{run_id}:task_filed:{FILED}",
        "task_key": FILED,
        "link": "/projects/fact/tasks/gh%3Ao%2Fr%237",
    }
    response = await client.post("/api/v1/notifications", json=body)
    assert response.status_code == HTTPStatus.CREATED, response.text
    created = response.json()
    assert (created["task_key"], created["severity"]) == (FILED, "info")  # about the task filed, not the report's
    return run_id


async def _open(client: AsyncClient) -> list[str]:
    return [n["task_key"] for n in (await client.get("/api/v1/notifications")).json()["items"]]


def _issue(state: str, *labels: str) -> Issue:
    return Issue(
        key=FILED,
        repo="o/r",
        node_id=None,
        title="fix(api): check the origin",
        state=state,
        close_reason="completed" if state == "closed" else None,
        labels=list(labels),
        updated_at=NOW,
        depends_on=[],
    )


@pytest.mark.parametrize(
    ("state", "labels"),
    [("open", ["fact:ready"]), ("closed", ["fact:planned"])],
)
async def test_it_resolves_once_the_mirror_sees_its_task_triaged(
    client: AsyncClient, app: FastAPI, state: str, labels: list[str]
) -> None:
    await _file(client)
    async with app.state.sessions() as session:
        await save_issues(session, [_issue("open", "fact:planned")], SYNCED, NOW)  # as filed: still waits
        await save_issues(session, [_issue("open", "fact:idea", "type:fix")], SYNCED, NOW)
        await session.commit()  # no label but `fact:ready` triages it
    assert await _open(client) == [FILED]

    async with app.state.sessions() as session:
        await save_issues(session, [_issue(state, *labels)], SYNCED, NOW)
        await session.commit()
    assert await _open(client) == []


async def test_a_run_of_the_task_resolves_it_and_a_retried_apply_sends_no_second_one(
    client: AsyncClient, app: FastAPI
) -> None:
    report = await _file(client)
    again = {
        "run_id": report,
        "notification_type": "task_filed",
        "title": "fix(api): check the origin",
        "dedupe_key": f"{report}:task_filed:{FILED}",
        "task_key": FILED,
    }
    assert (await client.post("/api/v1/notifications", json=again)).status_code == HTTPStatus.OK
    assert await _open(client) == [FILED]

    started = await _run(client, FILED)
    async with app.state.sessions() as session:
        run = await session.get(Run, started)
        assert run is not None
        await run_created(session, run)  # as a start records it: Plan, or Run now
        await session.commit()

    assert await _open(client) == []


async def test_the_sweep_resolves_one_whose_task_was_triaged_unseen(client: AsyncClient, app: FastAPI) -> None:
    await _file(client)
    async with app.state.sessions() as session:
        session.add(MirroredTask(key=FILED, project="fact", title="t", state="open", labels=["fact:planned"]))
        await session.commit()
        await resolve_stale(session, await id_of(session, "fact"))
        await session.commit()
    assert await _open(client) == [FILED]  # still planned, and never run

    async with app.state.sessions() as session:
        row = await session.get(MirroredTask, 1)
        assert row is not None
        row.labels = ["fact:ready"]
        await session.commit()
        await resolve_stale(session, await id_of(session, "fact"))
        await session.commit()
    assert await _open(client) == []
