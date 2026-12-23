"""`POST /api/v1/runs` after earlier runs of the task: their handoff note, an active run, and their notifications."""

# ruff: noqa: F811 - fixtures imported from run_start_env by name

from http import HTTPStatus

from fact.api.dry_start import DryStart
from fact.api.routers.run_start import RunStart, start_task
from fact.core.artifacts import handoff_key
from fact.core.models import Run
from fastapi import FastAPI
from httpx import AsyncClient
from run_start_env import Connection, FailingClient, app, finish, settings, start  # noqa: F401 - fixtures
from scheduler_env import connect_runner
from task_repo import PROJECT
from temporalio.service import RPCError, RPCStatusCode


async def test_the_next_run_gets_the_last_runs_handoff_note(app: FastAPI, client: AsyncClient) -> None:
    fake = FailingClient()
    app.state.temporal = Connection(fake)  # type: ignore[arg-type]
    first = (await start(client, task_key="gh:acme/app#6")).json()
    assert fake.inputs[0].handoff_ref is None
    update = {"status": "finished", "outcome": "needs_human", "started_at": "2026-11-01T00:00:00Z"}
    await client.patch(f"/api/v1/runs/{first['run_id']}", json=update)
    app.state.artifacts.put_bytes(handoff_key(first["run_id"]), b"## Handoff\n")

    again = await start(client, task_key="gh:acme/app#6")
    assert again.status_code == HTTPStatus.CREATED, again.text
    assert fake.inputs[1].handoff_ref == handoff_key(first["run_id"])
    assert fake.inputs[1].repos[0].branch == fake.inputs[0].repos[0].branch  # the same branch, so the same PR


async def test_a_start_without_handoff_gets_no_older_runs_note(app: FastAPI, client: AsyncClient) -> None:
    fake = FailingClient()
    app.state.temporal = Connection(fake)  # type: ignore[arg-type]
    first = (await start(client, task_key="gh:acme/app#6")).json()
    update = {"status": "finished", "outcome": "stopped", "started_at": "2026-11-01T00:00:00Z"}
    await client.patch(f"/api/v1/runs/{first['run_id']}", json=update)
    app.state.artifacts.put_bytes(handoff_key(first["run_id"]), b"## Handoff\n")
    second = (await start(client, task_key="gh:acme/app#6")).json()
    await client.patch(f"/api/v1/runs/{second['run_id']}", json=update)  # terminated: it wrote no note

    again = await start(client, task_key="gh:acme/app#6", handoff=False)
    assert again.status_code == HTTPStatus.CREATED, again.text
    assert fake.inputs[2].handoff_ref is None  # the first run's note predates the second's pushed work


async def test_start_refused_while_the_task_has_an_active_run(app: FastAPI, client: AsyncClient) -> None:
    app.state.temporal = Connection(FailingClient())  # type: ignore[arg-type]
    first = (await start(client, task_key="gh:acme/app#6")).json()
    for state in ("queued", "running", "waiting"):
        await client.patch(f"/api/v1/runs/{first['run_id']}", json={"status": state})
        again = await start(client, task_key="gh:acme/app#6")
        assert again.status_code == HTTPStatus.CONFLICT, again.text
        assert first["run_id"] in again.json()["detail"]
    assert len((await client.get("/api/v1/runs")).json()) == 1


async def test_start_after_every_earlier_run_ended(app: FastAPI, client: AsyncClient) -> None:
    fake = FailingClient(RPCError("down", RPCStatusCode.UNAVAILABLE, b""))
    app.state.temporal = Connection(fake)  # type: ignore[arg-type]
    assert (await start(client, task_key="gh:acme/app#6")).status_code == HTTPStatus.BAD_GATEWAY  # failed start
    first = (await start(client, task_key="gh:acme/app#6")).json()
    await finish(client, first["run_id"], "failed")
    second = (await start(client, task_key="gh:acme/app#6")).json()
    await finish(client, second["run_id"])
    again = await start(client, task_key="gh:acme/app#6")
    assert again.status_code == HTTPStatus.CREATED, again.text
    assert again.json()["workflow_id"] == "run-gh-acme-app-6-4"


async def test_a_later_run_of_the_task_resolves_the_earlier_runs_failure_and_hold(
    app: FastAPI, client: AsyncClient
) -> None:
    app.state.temporal = Connection(FailingClient())  # type: ignore[arg-type]
    first = (await start(client, task_key="gh:acme/app#6")).json()["run_id"]
    other = (await start(client, task_key="gh:acme/app#7", override_deps=True)).json()["run_id"]
    for run_id in (first, other):
        body = {
            "run_id": run_id,
            "notification_type": "run_failed",
            "title": "failed",
            "dedupe_key": f"{run_id}:run_failed",
        }
        await client.post("/api/v1/notifications", json=body)
        await finish(client, run_id, "failed")
    held = {"run_id": first, "notification_type": "task_held", "title": "held", "dedupe_key": f"{first}:held"}
    await client.post("/api/v1/notifications", json=held)

    assert (await start(client, task_key="gh:acme/app#6")).status_code == HTTPStatus.CREATED

    inbox = (await client.get("/api/v1/notifications")).json()["items"]
    assert [n["run_id"] for n in inbox] == [other]  # another task's failure still applies


async def test_a_dry_start_leaves_the_tasks_notifications_alone(app: FastAPI, client: AsyncClient) -> None:
    fake = FailingClient()
    app.state.temporal = Connection(fake)  # type: ignore[arg-type]
    first = (await start(client, task_key="gh:acme/app#6")).json()["run_id"]
    failed = {"run_id": first, "notification_type": "run_failed", "title": "failed", "dedupe_key": f"{first}:failed"}
    await client.post("/api/v1/notifications", json=failed)
    await finish(client, first, "failed")
    await connect_runner(app.state)

    async with app.state.sessions() as session:
        dry = DryStart(base_sha={"acme/app": "a" * 40, "acme/home": "b" * 40})
        started = await start_task(app.state, RunStart(task_key="gh:acme/app#6", project=PROJECT), session, dry=dry)

    assert fake.inputs[-1].dry
    async with app.state.sessions() as session:
        assert (await session.get(Run, started.run_id)).dry  # type: ignore[union-attr]
    inbox = (await client.get("/api/v1/notifications")).json()["items"]
    assert [n["run_id"] for n in inbox] == [first]  # a dry run asks no one, and answers no one either
