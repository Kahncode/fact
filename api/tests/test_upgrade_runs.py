"""`/upgrade/runs`: the runs on older versions a cloud upgrade looks at, and its record of those it stops."""

from http import HTTPStatus

from fact.api.factory_versions import record_current
from fastapi import FastAPI
from httpx import AsyncClient

OLD, NEW = "a" * 40, "b" * 40
CONFIG = "e" * 40


async def _run(client: AsyncClient, workflow_id: str, sha: str, status: str, *, slot: bool | None = None) -> str:
    """Make a run of `sha`'s version; `slot` False gives its slot back (a long wait), True then asks for one again."""
    body = {"workflow_id": workflow_id, "project": "fact", "task_key": f"task:{workflow_id}", "workflow_type": "std"}
    run_id = (await client.post("/api/v1/run-records", json=body)).json()["id"]
    update = {"status": status, "worker_version": f"{sha[:12]}+{CONFIG}", "config_version": CONFIG}
    assert (await client.patch(f"/api/v1/runs/{run_id}", json=update)).status_code == HTTPStatus.OK
    if slot is not None:
        await client.post(f"/api/v1/runs/{run_id}/slot", json={"ask": False})
        if slot:
            await client.post(f"/api/v1/runs/{run_id}/slot", json={"ask": True})
    return run_id


async def test_lists_the_open_runs_on_older_versions_and_which_wait_long(app: FastAPI, client: AsyncClient) -> None:
    await record_current(app.state.sessions, OLD, "0.1.0")
    await record_current(app.state.sessions, NEW, "0.1.1")
    app.state.factory_version = (NEW, "0.1.1")
    review = await _run(client, "review", OLD, "waiting", slot=False)
    computing = await _run(client, "computing", OLD, "running")
    asking = await _run(client, "asking", OLD, "running", slot=True)  # its wait is over: it asks for a slot
    await _run(client, "ended", OLD, "finished")
    await _run(client, "current", NEW, "waiting", slot=False)

    body = (await client.get("/api/v1/upgrade/runs")).json()

    assert body["factory_sha"] == NEW
    runs = {r["run_id"]: r for r in body["runs"]}
    assert set(runs) == {review, computing, asking}
    assert {r: runs[r]["long_wait"] for r in runs} == {review: True, computing: False, asking: False}
    assert runs[review]["factory_sha"] == OLD[:12]
    assert runs[review]["superseded_at"] is not None  # the drain limit counts from it
    assert runs[review]["restart"] is None


async def test_a_recorded_restart_is_listed_until_its_task_started_again(app: FastAPI, client: AsyncClient) -> None:
    await record_current(app.state.sessions, OLD, "0.1.0")
    await record_current(app.state.sessions, NEW, "0.1.1")
    app.state.factory_version = (NEW, "0.1.1")
    run_id = await _run(client, "review", OLD, "waiting", slot=False)
    path = f"/api/v1/upgrade/runs/{run_id}/restart"

    first = (await client.post(path, json={"cause": "long_wait"})).json()
    again = (await client.post(path, json={"cause": "drain_limit"})).json()  # a repeat keeps the first record
    await client.patch(f"/api/v1/runs/{run_id}", json={"status": "finished", "outcome": "stopped"})
    listed = (await client.get("/api/v1/upgrade/runs")).json()["runs"]
    await client.patch(path, json={"done": True})
    after = (await client.get("/api/v1/upgrade/runs")).json()["runs"]

    assert again == first
    assert first["cause"] == "long_wait"
    assert [(r["run_id"], r["status"], r["restart"]["stop_at"]) for r in listed] == [
        (run_id, "finished", first["stop_at"])
    ]
    assert after == []
    missing = await client.patch("/api/v1/upgrade/runs/nope/restart", json={"done": True})
    assert missing.status_code == HTTPStatus.NOT_FOUND
