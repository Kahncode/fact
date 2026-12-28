"""
Comparisons across runner pools (`fact.api.comparison_runs`, `comparison_waits`), and runs kept to one pool.

Acme declares two pools, `friend` first by priority, then `mine`, each with a runner connected and room for 3 runs. A
version is made current before the benchmark tasks are added, so no fill runs but where a test asks for one.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest
from benchmark_env import BENCHMARKS, URL, benchmark_runs, end_run, fill_through
from comparison_env import COMPARISONS, RARE, counts, read_comparison, ready, setup
from fact.api.scheduler import start_ready
from fact.api.sync.budget import Deadline
from fact.core.models import Run, Step
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.types import RunInput
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import FakeApp
from pass_env import sync_pass
from scheduler_env import FakeTemporal, connect_runner, declare_pools, write_config
from task_repo import PROJECT

FRIEND, MINE = f"{PROJECT}/friend", f"{PROJECT}/mine"
ON_FRIEND, ON_MINE = "default on friend", "default on mine"
POOLS = [setup("default", FRIEND), setup("default", MINE)]


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    project = checkout / ".fact" / "project.yaml"
    project.write_text(project.read_text(encoding="utf-8") + BENCHMARKS, encoding="utf-8")
    declare_pools(
        checkout, "{name: mine, max_concurrent_runs: 3}", "{name: friend, priority: 10, max_concurrent_runs: 3}"
    )
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, checkout)))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def temporal(app: FastAPI, acme_app: FakeApp) -> FakeTemporal:
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))
    app.state.temporal = FakeTemporal()
    await connect_runner(app.state, FRIEND, machine="friend-1")
    await connect_runner(app.state, MINE, machine="mine-1")
    return app.state.temporal


async def _compare(client: AsyncClient, key: str, setups: list[dict[str, str]], **more: Any) -> int:  # noqa: ANN401
    asked = {"setups": setups, "tasks": [key], "runs_each": 1, **more}
    started = await client.post(COMPARISONS, json=asked)
    assert started.status_code == HTTPStatus.CREATED, started.text
    return started.json()["id"]


async def _pause(client: AsyncClient, pool: str) -> None:
    paused = await client.put(f"/api/v1/pools/{pool}/pause", json={"reason": "holiday", "until": "2099-01-01T00:00Z"})
    assert paused.status_code == HTTPStatus.OK, paused.text


async def _resume(client: AsyncClient, pool: str) -> None:
    assert (await client.delete(f"/api/v1/pools/{pool}/pause")).is_success


def _pools(runs: list[RunInput]) -> list[str]:
    return [run.runner_pool for run in runs]


async def test_the_default_on_two_pools_is_compared_with_no_experiment_each_run_on_its_pool(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    [key] = await ready(app, client)
    comparison_id = await _compare(client, key, POOLS, runs_each=2, reference=1)

    runs = await fill_through(client, temporal, "cfg-1")

    assert _pools(runs) == [FRIEND, MINE, FRIEND, MINE]  # in turn, though `friend` has room for them all
    assert all(run.experiments == {} for run in runs)
    read = await read_comparison(client, comparison_id)
    assert (read["state"], read["experiment"], read["reference"]) == ("finished", None, ON_MINE)
    assert counts(read) == {ON_FRIEND: (2, 2), ON_MINE: (2, 2)}  # no run reaches an experiment, and none is left out


async def test_two_variants_are_compared_without_the_default_one_of_them_the_reference(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, checkout: Path
) -> None:
    project = checkout / ".fact" / "project.yaml"
    one = '      "on": {probability: 0.000000000001}\n'
    text = project.read_text(encoding="utf-8")
    assert one in text
    project.write_text(text.replace(one, f'{one}      "off": {{probability: 0}}\n'), encoding="utf-8")
    [key] = await ready(app, client)
    comparison_id = await _compare(client, key, [setup("on", MINE), setup("off", MINE)], experiment=RARE, reference=1)

    runs = await fill_through(client, temporal, "cfg-1", reached=RARE)
    async with app.state.sessions() as session:
        for run, cost in zip(runs, (1, 2), strict=True):
            (await session.get_one(Run, run.run_id)).cost_usd = cost
        await session.commit()

    assert [run.experiments[RARE].variant for run in runs] == ["on", "off"]
    on, off = (await read_comparison(client, comparison_id))["results"]
    assert (on["setup"], on["cost_usd"]["change"]) == ("on", pytest.approx(-0.5))
    assert (off["setup"], off["cost_usd"]["change"]) == ("off", None)


async def test_a_default_run_counts_only_for_the_setup_of_the_pool_it_ran_on_whole(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    [key] = await ready(app, client)
    assert (await client.post(f"{URL}/run", json={"task_key": key})).status_code == HTTPStatus.OK
    done = await fill_through(client, temporal, "cfg-1")  # the timeline's 2, by priority
    assert _pools(done) == [FRIEND, FRIEND]
    async with app.state.sessions() as session:  # one began on `mine` and moved after a long wait
        session.add(Step(run_id=done[0].run_id, stage_id="plan", executor="agent", pool=MINE))
        await session.commit()

    comparison_id = await _compare(client, key, POOLS)

    read = await read_comparison(client, comparison_id)
    assert (read["runs_ended"], counts(read)) == (1, {ON_FRIEND: (1, 1), ON_MINE: (0, 0)})
    added = (await fill_through(client, temporal, "cfg-1", tuple(done)))[len(done) :]
    assert _pools(added) == [MINE]


async def test_a_new_version_starts_the_projects_repetitions_whatever_its_pools(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    [key] = await ready(app, client)
    assert (await client.post(f"{URL}/run", json={"task_key": key})).status_code == HTTPStatus.OK

    runs = await fill_through(client, temporal, "cfg-1")

    [point] = (await client.get(f"{URL}/tasks/{key}/points")).json()
    assert (len(runs), point["repetitions"]) == (2, 2)
    assert [run["pool"] for run in point["run_list"]] == [FRIEND, FRIEND]


async def test_a_comparison_waits_for_its_setups_pool_says_so_and_holds_no_other_run_back(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    key, other = await ready(app, client, 2)
    await _pause(client, MINE)
    comparison_id = await _compare(client, key, [setup("default", MINE), setup("default", FRIEND)])

    read = await read_comparison(client, comparison_id)
    assert (read["state"], read["waits_for"], read["waits_for_pool"]) == ("waiting", "pool_paused", MINE)
    assert (await client.post(f"{URL}/run", json={"task_key": other})).status_code == HTTPStatus.OK
    assert [(run.task.key, run.runner_pool) for run in benchmark_runs(temporal)] == [(other, FRIEND)]

    await _resume(client, MINE)
    await start_ready(app.state, PROJECT)
    assert (key, MINE) in [(run.task.key, run.runner_pool) for run in benchmark_runs(temporal)]


async def test_a_comparisons_run_asks_its_slot_back_from_its_own_pool_alone(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    [key] = await ready(app, client)
    await _compare(client, key, [setup("default", MINE), setup("default", FRIEND)])
    [run] = benchmark_runs(temporal)
    await _pause(client, MINE)
    slot = f"/api/v1/runs/{run.run_id}/slot"

    await client.post(slot, json={"ask": False})
    waiting = (await client.post(slot, json={"ask": True})).json()
    await start_ready(app.state, PROJECT)

    assert waiting["wants_slot"] is True
    assert temporal.granted == []  # `friend` is free all along
    shown = (await client.get(f"/api/v1/runs/{run.run_id}")).json()
    assert shown["pool_hold"]["pool"] == MINE
    await _resume(client, MINE)
    await start_ready(app.state, PROJECT)
    assert [pool for _, pool in temporal.granted] == [MINE]


async def test_setups_of_one_pool_that_ran_mostly_on_different_machines_are_named(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    [key] = await ready(app, client)
    setups = [setup("default", MINE), setup("on", MINE)]
    comparison_id = await _compare(client, key, setups, experiment=RARE)
    at = datetime(2026, 12, 28, tzinfo=UTC)
    for machine in ("mine-1", "mine-2"):
        [run] = [each for each in benchmark_runs(temporal) if await _going(app, each)]
        async with app.state.sessions() as session:
            for stage, where, minutes in (("setup", "mine-1", 1), ("implement", machine, 9)):
                step = Step(run_id=run.run_id, stage_id=stage, executor="agent", pool=MINE, machine_id=where)
                step.started_at, step.ended_at = at, at + timedelta(minutes=minutes)
                session.add(step)
            await session.commit()
        await end_run(client, run, "cfg-1", reached=RARE)

    read = await read_comparison(client, comparison_id)

    assert read["machines"] == [{"setup": "default", "machine": "mine-1"}, {"setup": "on", "machine": "mine-2"}]


async def _going(app: FastAPI, run: RunInput) -> bool:
    async with app.state.sessions() as session:
        return (await session.get_one(Run, run.run_id)).status != "finished"


async def test_run_on_a_task_keeps_to_the_pool_picked_and_waits_while_it_is_paused(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await client.post("/api/v1/scheduler/off")  # no other task takes a slot
    await _pause(client, MINE)
    url = f"/api/v1/projects/{PROJECT}/experiments/{RARE}/runs"
    body = {"task_key": "gh:acme/app#4", "variant": "on", "pool": MINE}
    unknown = await client.post(url, json=body | {"pool": f"{PROJECT}/nope"})

    started = (await client.post(url, json=body)).json()
    await start_ready(app.state, PROJECT)

    assert unknown.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    assert temporal.inputs[started["workflow_id"]][1].starts_without_slot is True
    held = (await client.get(f"/api/v1/runs/{started['run_id']}")).json()["pool_hold"]
    assert (started["pool"], held["pool"], held["held_by"], temporal.granted) == (None, MINE, "pool_pause", [])
    await _resume(client, MINE)
    await start_ready(app.state, PROJECT)
    assert temporal.granted == [(started["workflow_id"], MINE)]

    await client.patch(f"/api/v1/runs/{started['run_id']}", json={"status": "finished", "outcome": "stopped"})
    again = {"task_key": "gh:acme/app#4", "project": PROJECT, "restart_of": started["run_id"]}
    restarted = (await client.post("/api/v1/runs", json=again)).json()
    async with app.state.sessions() as session:
        assert (await session.get_one(Run, restarted["run_id"])).kept_pool == MINE


async def test_a_run_kept_to_a_pool_without_a_runner_says_so(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await client.post("/api/v1/scheduler/off")
    stale = datetime.now(UTC) - timedelta(days=1)
    await connect_runner(app.state, MINE, machine="mine-1", seen=stale)
    url = f"/api/v1/projects/{PROJECT}/experiments/{RARE}/runs"

    started = (await client.post(url, json={"task_key": "gh:acme/app#4", "variant": "on", "pool": MINE})).json()

    held = (await client.get(f"/api/v1/runs/{started['run_id']}")).json()["pool_hold"]
    assert (held["pool"], held["held_by"]) == (MINE, "no_runner")
    assert temporal.granted == []
