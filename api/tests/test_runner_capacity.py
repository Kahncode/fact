"""
`start_next` within the live capacity of its pool: the free slots its connected runners advertise.

A runner advertises its slots with `PUT /runner/heartbeat`; without one connected nothing starts, a start takes one
of the free slots it advertised, a runner unseen for two minutes is gone, and one coming back fills its pool at once.
"""

from collections.abc import Iterator
from datetime import timedelta
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api.auth import pool_tokens
from fact.api.pool_loads import pool_loads
from fact.api.scheduler import start_all, start_next
from fact.api.sync.budget import Deadline
from fact.api.sync.run import sync_pass
from fact.core.model_columns import utcnow
from fact.core.pools import RunnerPoolSettings, keyed
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import FakeApp
from scheduler_env import FakeTemporal, connect_runner, write_config
from task_repo import PROJECT

POOL = "acme/local"  # acme's own pool
NONE_CONNECTED = f"no runner of pool {POOL} is connected"
HEARTBEAT = "/api/v1/runner/heartbeat"


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, checkout, pool_cap=3)))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def temporal(app: FastAPI, acme_app: FakeApp) -> FakeTemporal:
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))  # type: ignore[arg-type]
    app.state.temporal = FakeTemporal()
    return app.state.temporal


async def _runner(app: FastAPI, machine: str = "m1") -> dict[str, str]:
    """Return the headers of a runner of `POOL` on `machine`, with a pool token of its own."""
    async with app.state.sessions() as session:
        token = (await pool_tokens.create(session, POOL, machine)).token
    return {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": machine}


def _heartbeat(free: int, machine: str = "m1") -> dict:
    return {"machine_id": machine, "pools": [{"pool": POOL, "slots": 2, "free": free}]}


async def test_with_no_runner_connected_nothing_starts_and_the_preview_says_why(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    assert (await start_next(app.state, PROJECT)).reason == NONE_CONNECTED
    assert temporal.started == []

    preview = (await client.get("/api/v1/scheduler/preview")).json()

    pool = next(p for p in preview["pools"] if p["pool"] == POOL)
    assert (pool["runners"], pool["hold"]) == ([], NONE_CONNECTED)
    assert {(t["hold"], t["detail"]) for t in preview["tasks"] if t["hold"] == "runners"} == {
        ("runners", NONE_CONNECTED)
    }


async def test_starts_never_exceed_the_free_slots_the_runners_advertise(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await connect_runner(app.state, free=1)
    await connect_runner(app.state, free=1, machine="m2")

    await start_all(app.state)

    assert len(temporal.started) == 2  # the cap is 3, the runners advertise 2  # noqa: PLR2004
    result = await start_next(app.state, PROJECT)
    assert result.reason == f"the runners of pool {POOL} have no free slot"
    pools = (await client.get("/api/v1/pools")).json()
    runners = next(p for p in pools if p["name"] == POOL)["runners"]
    assert [(r["machine_id"], r["slots"], r["free"]) for r in runners] == [("m1", 1, 0), ("m2", 1, 0)]


async def test_two_machines_join_one_pool_each_with_its_token_and_its_cap_counts_both(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    """A token per machine (a token is one runner), each its own slots: the pool's cap counts them together."""
    for machine in ("pc", "laptop"):
        async with app.state.sessions() as session:
            token = (await pool_tokens.create(session, POOL, machine)).token
        runner = {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": machine}
        beat = await client.put(HEARTBEAT, json=_heartbeat(free=2, machine=machine), headers=runner)
        assert beat.status_code == HTTPStatus.OK, beat.text
    shared = {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": "pc"}  # laptop's token, bound to laptop
    refused = await client.put(HEARTBEAT, json=_heartbeat(free=2, machine="pc"), headers=shared)
    assert refused.status_code == HTTPStatus.FORBIDDEN

    await start_all(app.state)

    assert len(temporal.started) == 3  # four slots free across the two machines, the pool's cap is 3  # noqa: PLR2004
    assert (await start_next(app.state, PROJECT)).reason == f"runner pool {POOL} max_concurrent_runs 3 reached"
    pools = (await client.get("/api/v1/pools")).json()
    runners = next(p for p in pools if p["name"] == POOL)["runners"]
    assert sorted((r["machine_id"], r["slots"]) for r in runners) == [("laptop", 2), ("pc", 2)]
    assert sum(r["free"] for r in runners) == 1  # each start took one of a machine's free slots


async def test_a_runner_unseen_for_two_minutes_is_gone_and_its_return_fills_the_pool(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await connect_runner(app.state, free=2, seen=utcnow() - timedelta(minutes=2, seconds=1))
    assert (await start_next(app.state, PROJECT)).reason == NONE_CONNECTED

    response = await client.put(HEARTBEAT, json=_heartbeat(free=2), headers=await _runner(app))

    assert response.status_code == HTTPStatus.OK, response.text
    assert response.json()["woke"] == [POOL]
    assert len(temporal.started) == 2  # started after the response, with no sync pass  # noqa: PLR2004


async def test_a_heartbeat_that_keeps_free_slots_wakes_nothing(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    runner = await _runner(app)
    assert (await client.put(HEARTBEAT, json=_heartbeat(free=0), headers=runner)).json()["woke"] == []
    assert (await client.put(HEARTBEAT, json=_heartbeat(free=1), headers=runner)).json()["woke"] == [POOL]
    assert (await client.put(HEARTBEAT, json=_heartbeat(free=1), headers=runner)).json()["woke"] == []
    assert temporal.started == ["run-gh-acme-app-4-1"]


async def test_a_pool_token_advertises_only_its_own_pool_and_machine(app: FastAPI, client: AsyncClient) -> None:
    async with app.state.sessions() as session:
        token = (await pool_tokens.create(session, POOL, "test")).token
    runner = {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": "m1"}
    other_pool = {"machine_id": "m1", "pools": [{"pool": "beta/local", "slots": 1, "free": 1}]}
    assert (await client.put(HEARTBEAT, json=other_pool, headers=runner)).status_code == HTTPStatus.FORBIDDEN
    other_machine = _heartbeat(free=1, machine="m2")
    assert (await client.put(HEARTBEAT, json=other_machine, headers=runner)).status_code == HTTPStatus.FORBIDDEN
    assert (await client.put(HEARTBEAT, json=_heartbeat(free=1), headers=runner)).status_code == HTTPStatus.OK


async def test_a_runner_holding_its_pool_advertises_no_slot_and_the_pool_says_why(
    app: FastAPI,
    client: AsyncClient,
    temporal: FakeTemporal,  # noqa: ARG001 - the pool's tasks synced
) -> None:
    held = {"pool": POOL, "slots": 2, "free": 2, "hold": "Docker is not available on this runner"}
    beat = {"machine_id": "kryopc", "pools": [held]}
    runner = await _runner(app, "kryopc")
    assert (await client.put("/api/v1/runner/heartbeat", json=beat, headers=runner)).json() == {"woke": []}

    preview = (await client.get("/api/v1/scheduler/preview")).json()

    pool = next(p for p in preview["pools"] if p["pool"] == POOL)
    assert [(r["machine_id"], r["free"]) for r in pool["runners"]] == [("kryopc", 0)]
    assert pool["hold"] == f"the runners of pool {POOL} have no free slot (runner kryopc: {held['hold']})"


async def test_a_github_pool_is_held_until_a_long_lived_runner_of_its_project_hosts_its_workflows(app: FastAPI) -> None:
    """Its jobs start per run, but the project's workflows run on a long-lived runner of one of its pools."""
    github = keyed("acme", RunnerPoolSettings(name="actions", type="github"))
    factory = keyed("_factory", RunnerPoolSettings(name="actions", type="github"))
    local = keyed("acme", RunnerPoolSettings(name="local"))

    async def hold(*pools: RunnerPoolSettings) -> str:
        async with app.state.sessions() as session:
            return (await pool_loads(session, pools))[0].hold

    missing = "no long-lived runner of project acme's pools is connected to run its workflows"
    assert await hold(github, local) == missing
    assert await hold(factory) == ""  # the factory's workflows run in the control worker

    await connect_runner(app.state, pool="beta/local")  # another project's runner hosts nothing of acme's
    assert await hold(github, local) == missing
    await connect_runner(app.state)  # acme/local's
    assert await hold(github, local) == ""


async def test_each_connected_runner_says_how_it_runs_the_pool(app: FastAPI, client: AsyncClient) -> None:
    docker = {"machine_id": "m1", "pools": [{"pool": POOL, "type": "docker", "slots": 1, "free": 1}]}
    assert (await client.put(HEARTBEAT, json=docker, headers=await _runner(app))).status_code == HTTPStatus.OK
    silent = await client.put(HEARTBEAT, json=_heartbeat(free=1, machine="m2"), headers=await _runner(app, "m2"))
    assert silent.status_code == HTTPStatus.OK

    pools = (await client.get("/api/v1/pools")).json()
    preview = (await client.get("/api/v1/scheduler/preview")).json()

    for runners in (
        next(p for p in pools if p["name"] == POOL)["runners"],
        next(p for p in preview["pools"] if p["pool"] == POOL)["runners"],
    ):
        assert [(r["machine_id"], r["type"]) for r in runners] == [("m1", "docker"), ("m2", None)]


@pytest.mark.usefixtures("temporal")
async def test_a_runner_that_says_it_stopped_is_gone_at_once_and_back_at_its_next_heartbeat(
    app: FastAPI, client: AsyncClient
) -> None:
    runner = await _runner(app)
    beat = _heartbeat(free=0)
    beat["pools"][0]["shared"] = True

    async def shown() -> tuple[bool, bool]:
        pools = (await client.get("/api/v1/pools")).json()
        (row,) = next(p for p in pools if p["name"] == POOL)["connections"]
        return row["connected"], row["shared"]

    await client.put(HEARTBEAT, json=beat, headers=runner)
    assert await shown() == (True, True)

    assert (await client.delete(HEARTBEAT, headers=runner)).status_code == HTTPStatus.NO_CONTENT
    assert await shown() == (False, True)
    assert (await start_next(app.state, PROJECT)).reason == NONE_CONNECTED

    await client.put(HEARTBEAT, json=beat, headers=runner)
    assert (await shown())[0]
