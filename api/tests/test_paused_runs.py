"""
Which runs read Paused, why and until when, in every answer that shows one (`runs.md`, A paused run).

Acme has two pools: `local`, served by `pc-1`, and `cloud`, which no runner ever joined. Temporal is a fake recording
each start.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest
from fact.api.auth import pool_tokens
from fact.api.scheduler import start_next
from fact.api.sync.budget import Deadline
from fact.core.capacity import GONE_AFTER
from fact.core.enums import RunTrigger
from fact.core.models import Run, Step
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import FakeApp
from pass_env import sync_pass
from scheduler_env import FakeTemporal, connect_runner, declare_pools, write_config
from task_repo import PROJECT

POOL, CLOUD, MACHINE = "acme/local", "acme/cloud", "pc-1"
TASK = "gh:acme/app#4"
UNTIL = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=1)
RUNNING = {"runs": "running", "task": "running", "group": "running", "counts": (1, 0)}
PAUSED = {"runs": "paused", "task": "paused", "group": "paused", "counts": (0, 1)}


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    declare_pools(acme_home, "{name: cloud}", "{name: local, max_concurrent_runs: 1}")
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, acme_home)))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def run_id(app: FastAPI, client: AsyncClient, acme_app: FakeApp) -> str:
    """Start #4, the one run going: its session step runs on `pc-1`, and the scheduler starts nothing more."""
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))
    app.state.temporal = FakeTemporal()
    await connect_runner(app.state, POOL, machine=MACHINE)
    found = (await start_next(app.state, PROJECT)).started[0].run_id
    await client.post("/api/v1/scheduler/off")
    await client.patch(f"/api/v1/runs/{found}", json={"status": "running"})
    await _step(app, found, "implement", executor="agent", pool=POOL, machine_id=MACHINE)
    return found


async def _step(app: FastAPI, run_id: str, stage_id: str, **fields: Any) -> None:  # noqa: ANN401
    values = {"status": "running", "started_at": datetime.now(UTC), "executor": "shell"} | fields
    async with app.state.sessions() as session, session.begin():
        session.add(Step(run_id=run_id, stage_id=stage_id, **values))


async def _pause(app: FastAPI, client: AsyncClient, pool: str = POOL, until: datetime = UNTIL) -> None:
    async with app.state.sessions() as session:
        token = (await pool_tokens.create(session, pool, "test")).token
    headers = {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": MACHINE}
    body = {"until": until.isoformat(), "reason": "five_hour 91%"}
    response = await client.put(f"/api/v1/pools/{pool}/pause", json=body, headers=headers)
    assert response.status_code == HTTPStatus.OK, response.text


async def _ask(client: AsyncClient, run_id: str) -> None:
    """Stop before the run's next step, as a held run does: its slot given back, then one asked for."""
    for ask in (False, True):
        assert (await client.post(f"/api/v1/runs/{run_id}/slot", json={"ask": ask})).status_code == HTTPStatus.OK


async def _paused(client: AsyncClient, run_id: str) -> dict[str, Any] | None:
    return (await client.get(f"/api/v1/runs/{run_id}")).json()["paused"]


async def _read(client: AsyncClient, run_id: str) -> dict[str, Any]:
    """Read how every reader shows the run and its task; each filter lists the run once, with its count."""
    listed = {}
    for status in ("running", "paused"):
        response = await client.get(f"/api/v1/projects/{PROJECT}/runs", params={"status": status})
        listed[status] = [row["id"] for row in response.json()]
        assert response.headers["X-Total-Count"] == str(len(listed[status]))
    tasks = f"/api/v1/projects/{PROJECT}/tasks"
    states = [
        state
        for state in ("running", "paused", "needs_you", "in_review", "planning")
        if (await client.get(tasks, params={"shown_state": state})).json()["total"]
    ]
    groups = (await client.get(f"/api/v1/projects/{PROJECT}/task-queue")).json()["groups"]
    going = [g["group"] for g in groups if g["group"] in {"asking", "running", "paused"}]
    activity = {row["project"]: row for row in (await client.get("/api/v1/project-activity")).json()}[PROJECT]
    row = next(r for r in (await client.get("/api/v1/runs")).json() if r["id"] == run_id)
    task = (await client.get(tasks, params={"key": TASK})).json()["tasks"][0]
    page = (await client.get(f"{tasks}/{TASK.replace('#', '%23')}")).json()
    whys = [row["paused"], task["last_run"]["paused"], page["last_run"]["paused"], page["runs"][0]["paused"]]
    assert whys == [await _paused(client, run_id)] * 4
    [listed_as] = [status for status, ids in listed.items() if ids == [run_id]]
    [state], [group] = states, going or [None]
    return {"runs": listed_as, "task": state, "group": group, "counts": (activity["running"], activity["paused"])}


async def test_a_run_reads_paused_once_it_stopped_in_its_paused_pool_though_another_pool_has_no_runner(
    app: FastAPI, client: AsyncClient, run_id: str
) -> None:
    await _pause(app, client)
    assert await _read(client, run_id) == RUNNING  # its step goes on

    await _ask(client, run_id)

    assert await _read(client, run_id) == PAUSED
    why = await _paused(client, run_id)
    assert why is not None
    assert (why["cause"], why["pool"], datetime.fromisoformat(why["until"])) == ("usage_reserve", POOL, UNTIL)


async def test_the_open_runs_are_those_of_every_status_but_finished_and_the_paused_ones(
    app: FastAPI, client: AsyncClient, run_id: str
) -> None:
    await _pause(app, client)
    await _ask(client, run_id)
    ids = {}
    for status in ("queued", "running", "waiting", "finished"):
        fields = {"workflow_id": status, "project": PROJECT, "task_key": f"task:{status}", "workflow_type": "task"}
        ids[status] = (await client.post("/api/v1/run-records", json=fields)).json()["id"]
        await client.patch(f"/api/v1/runs/{ids[status]}", json={"status": status})
    assert await _paused(client, run_id) is not None

    listed = (await client.get("/api/v1/runs", params={"open": True})).json()

    assert {row["id"] for row in listed} == {run_id, ids["queued"], ids["running"], ids["waiting"]}


async def test_of_several_paused_pools_the_one_that_ends_first_is_named(
    app: FastAPI, client: AsyncClient, run_id: str
) -> None:
    await _pause(app, client, until=UNTIL + timedelta(hours=1))
    await _pause(app, client, CLOUD)

    await _ask(client, run_id)

    assert (await _paused(client, run_id) or {})["pool"] == CLOUD


async def test_a_run_asking_for_a_slot_with_no_pool_paused_and_no_runner_connected_reads_paused(
    app: FastAPI, client: AsyncClient, run_id: str
) -> None:
    await connect_runner(app.state, POOL, machine=MACHINE, seen=datetime.now(UTC) - GONE_AFTER)

    await _ask(client, run_id)

    assert (await _paused(client, run_id) or {})["cause"] == "no_runner"


async def test_a_run_waiting_only_for_a_free_slot_reads_running(app: FastAPI, client: AsyncClient, run_id: str) -> None:
    await _pause(app, client, CLOUD)  # its other pool alone is paused
    await connect_runner(app.state, POOL, machine=MACHINE, free=0)

    await _ask(client, run_id)

    assert await _read(client, run_id) == RUNNING


async def test_a_run_whose_machine_is_gone_reads_paused_until_its_runner_is_back(
    app: FastAPI, client: AsyncClient, run_id: str
) -> None:
    assert await _read(client, run_id) == RUNNING
    await connect_runner(app.state, POOL, machine="pc-2")  # another of the pool does not have its workspace

    await connect_runner(app.state, POOL, machine=MACHINE, seen=datetime.now(UTC) - GONE_AFTER)

    assert await _read(client, run_id) == PAUSED
    why = await _paused(client, run_id)
    assert why is not None
    assert (why["cause"], why["machine_id"], why["until"]) == ("runner_disconnected", MACHINE, None)
    await connect_runner(app.state, POOL, machine=MACHINE)
    assert await _read(client, run_id) == RUNNING


@pytest.mark.parametrize(
    ("step", "shown"),
    [
        (("approve", "gate"), {"task": "needs_you", "group": "asking"}),
        (("wait_for_review", "gate"), {"task": "in_review", "group": "running"}),
        (("wait_for_ci", "shell"), {"task": "running", "group": "running"}),
    ],
)
async def test_a_run_waiting_on_a_person_a_review_or_ci_reads_as_that_wait(
    app: FastAPI, client: AsyncClient, run_id: str, step: tuple[str, str], shown: dict[str, str]
) -> None:
    stage_id, executor = step
    await _step(app, run_id, stage_id, executor=executor, status="waiting")

    await connect_runner(app.state, POOL, machine=MACHINE, seen=datetime.now(UTC) - GONE_AFTER)

    assert await _read(client, run_id) == RUNNING | shown


async def test_a_chats_run_on_a_gone_machine_leaves_its_task_planning(
    app: FastAPI, client: AsyncClient, run_id: str
) -> None:
    async with app.state.sessions() as session, session.begin():
        (await session.get_one(Run, run_id)).trigger = RunTrigger.PLAN

    await connect_runner(app.state, POOL, machine=MACHINE, seen=datetime.now(UTC) - GONE_AFTER)

    assert await _read(client, run_id) == PAUSED | {
        "task": "planning",
        "group": None,
    }  # the Queue has the task's own work


async def _beat(app: FastAPI, client: AsyncClient, pool: str, *runs: str, machine: str = MACHINE) -> dict[str, Any]:
    """Send the heartbeat of a runner whose token is `pool`'s, `runs` on it; return what it is answered of the pool."""
    async with app.state.sessions() as session:
        token = (await pool_tokens.create(session, pool, "beat")).token
    headers = {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": machine}
    body = {"machine_id": machine, "pools": [{"pool": pool, "slots": 2, "free": 0, "runs": list(runs)}]}
    response = await client.put("/api/v1/runner/heartbeat", json=body, headers=headers)
    assert response.status_code == HTTPStatus.OK, response.text
    [answered] = response.json()["pools"]
    assert answered["pool"] == pool
    return answered


async def test_a_heartbeat_is_answered_its_pools_pause_and_each_run_as_the_runs_list_shows_it(
    app: FastAPI, client: AsyncClient, run_id: str
) -> None:
    assert (await _beat(app, client, POOL, run_id))["pause"] is None
    await _pause(app, client)

    going = await _beat(app, client, POOL, run_id)

    assert datetime.fromisoformat(going["pause"]["until"]) == UNTIL
    [row] = (await client.get("/api/v1/runs")).json()
    stage = row["current_stage"]["label"]
    assert going["runs"] == [{"id": run_id, "task": "app#4", "status": row["status"], "stage": stage}]
    assert (row["status"], row["paused"]) == ("running", None)  # its step goes on

    await _ask(client, run_id)
    left = await _beat(app, client, POOL)  # it stopped before its next step and left the machine

    assert left["runs"] == [{"id": run_id, "task": "app#4", "status": "paused", "stage": None}]


async def test_a_heartbeat_is_answered_no_run_of_another_pool_even_one_it_names(
    app: FastAPI, client: AsyncClient, run_id: str
) -> None:
    await _pause(app, client)

    assert await _beat(app, client, CLOUD, run_id, machine="pc-2") == {"pool": CLOUD, "pause": None, "runs": []}


async def test_a_restart_with_no_pool_yet_is_listed_in_the_pool_whose_pause_holds_it(
    app: FastAPI, client: AsyncClient, run_id: str
) -> None:
    await _pause(app, client)
    await _ask(client, run_id)
    async with app.state.sessions() as session, session.begin():
        (await session.get_one(Run, run_id)).pool = None

    assert [run["status"] for run in (await _beat(app, client, POOL))["runs"]] == ["paused"]
    assert (await _beat(app, client, CLOUD, machine="pc-2"))["runs"] == []
